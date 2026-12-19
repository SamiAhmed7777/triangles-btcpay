using System.Threading.Tasks;
using BTCPayServer.Abstractions.Constants;
using BTCPayServer.Client;
using BTCPayServer.Data;
using BTCPayServer.Payments;
using BTCPayServer.Plugins.Triangles.Data;
using BTCPayServer.Plugins.Triangles.Payments;
using BTCPayServer.Services.Invoices;
using BTCPayServer.Services.Stores;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;

namespace BTCPayServer.Plugins.Triangles.Controllers;

[Route("stores/{storeId}/triangles")]
[Authorize(Policy = Policies.CanModifyStoreSettings, AuthenticationSchemes = AuthenticationSchemes.Cookie)]
public class UIStoresTriController : Controller
{
    private readonly StoreRepository _storeRepository;
    private readonly PaymentMethodHandlerDictionary _handlers;
    private readonly TriAddressPool _pool;

    public UIStoresTriController(
        StoreRepository storeRepository,
        PaymentMethodHandlerDictionary handlers,
        TriAddressPool pool)
    {
        _storeRepository = storeRepository;
        _handlers = handlers;
        _pool = pool;
    }

    [HttpGet("")]
    public async Task<IActionResult> Settings(string storeId)
    {
        var store = await _storeRepository.FindStore(storeId);
        if (store is null)
        {
            return NotFound();
        }
        var pmi = PaymentTypes.CHAIN.GetPaymentMethodId("TRI");
        var handler = (TriPaymentMethodHandler)_handlers[pmi];
        var enabled = store.GetPaymentMethodConfig(pmi, onlyEnabled: true) is not null;
        var conf = store.GetPaymentMethodConfig(pmi);
        var details = conf is null ? new TriPaymentPromptDetails() : handler.ParsePaymentMethodConfig(conf);

        var vm = new TriStoreSettingsViewModel
        {
            StoreId = storeId,
            Enabled = enabled,
            InvoiceSettledConfirmationThreshold = details.InvoiceSettledConfirmationThreshold,
            FreeAddresses = await _pool.FreeCountAsync(storeId),
            TotalAddresses = await _pool.CountAllAsync(storeId)
        };
        return View(vm);
    }

    [HttpPost("")]
    public async Task<IActionResult> Settings(string storeId, TriStoreSettingsViewModel vm)
    {
        var store = await _storeRepository.FindStore(storeId);
        if (store is null)
        {
            return NotFound();
        }
        var pmi = PaymentTypes.CHAIN.GetPaymentMethodId("TRI");
        var handler = (TriPaymentMethodHandler)_handlers[pmi];

        var details = new TriPaymentPromptDetails
        {
            InvoiceSettledConfirmationThreshold = vm.InvoiceSettledConfirmationThreshold
        };
        store.SetPaymentMethodConfig(handler, details);

        var blob = store.GetStoreBlob();
        blob.SetExcluded(pmi, !vm.Enabled);
        store.SetStoreBlob(blob);

        await _storeRepository.UpdateStore(store);
        TempData[WellKnownTempData.SuccessMessage] = "TRI settings saved.";
        return RedirectToAction(nameof(Settings), new { storeId });
    }
}

public class TriStoreSettingsViewModel
{
    public string StoreId { get; set; } = string.Empty;
    public bool Enabled { get; set; }
    public int? InvoiceSettledConfirmationThreshold { get; set; }
    public int FreeAddresses { get; set; }
    public int TotalAddresses { get; set; }
}
