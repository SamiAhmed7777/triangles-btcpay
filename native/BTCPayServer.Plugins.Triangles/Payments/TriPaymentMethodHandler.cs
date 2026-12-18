using System;
using System.Threading.Tasks;
using BTCPayServer.Data;
using BTCPayServer.Payments;
using BTCPayServer.Plugins.Triangles.Configuration;
using BTCPayServer.Plugins.Triangles.Data;
using BTCPayServer.Plugins.Triangles.Services;
using Microsoft.Extensions.Logging;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;

namespace BTCPayServer.Plugins.Triangles.Payments;

public class TriPaymentMethodHandler : IPaymentMethodHandler
{
    private readonly TriNetwork _network;
    private readonly TriConfiguration _configuration;
    private readonly TriAddressPool _pool;
    private readonly ILogger<TriPaymentMethodHandler> _logger;

    public TriPaymentMethodHandler(
        TriNetwork network,
        TriConfiguration configuration,
        TriAddressPool pool,
        ILogger<TriPaymentMethodHandler> logger)
    {
        _network = network;
        _configuration = configuration;
        _pool = pool;
        _logger = logger;
        PaymentMethodId = PaymentTypes.CHAIN.GetPaymentMethodId(network.CryptoCode);
    }

    public JsonSerializer Serializer { get; } = BlobSerializer.CreateSerializer().Serializer;
    public PaymentMethodId PaymentMethodId { get; }

    public bool IsConfigured => _configuration.Get(_network.CryptoCode)?.DaemonRpcUri is not null;

    private TriRpcClient? CreateClient()
    {
        var item = _configuration.Get(_network.CryptoCode);
        if (item?.DaemonRpcUri is null)
        {
            return null;
        }
        return new TriRpcClient(item.DaemonRpcUri, item.Username, item.Password);
    }

    public Task BeforeFetchingRates(PaymentMethodContext context)
    {
        context.Prompt.Currency = _network.CryptoCode;
        context.Prompt.Divisibility = _network.Divisibility;
        return Task.CompletedTask;
    }

    public async Task ConfigurePrompt(PaymentMethodContext context)
    {
        using var rpc = CreateClient();
        if (rpc is null)
        {
            throw new PaymentMethodUnavailableException("BTCPAY_TRI_DAEMON_URI is not configured");
        }

        try
        {
            await rpc.GetBlockCountAsync();
        }
        catch (Exception ex)
        {
            throw new PaymentMethodUnavailableException($"TRI node is not available: {ex.Message}");
        }

        var invoice = context.InvoiceEntity;
        var address = await _pool.ReserveAsync(invoice.StoreId, invoice.Id);
        if (address is null)
        {
            // Pool empty: ask the node wallet for one address for this store, persist it, then reserve it.
            var fresh = await rpc.GetNewAddressAsync(invoice.StoreId);
            await _pool.AddAsync(invoice.StoreId, fresh);
            address = await _pool.ReserveAsync(invoice.StoreId, invoice.Id);
        }
        if (address is null)
        {
            throw new PaymentMethodUnavailableException("No free TRI address could be reserved");
        }

        var config = ParsePaymentMethodConfig(context.PaymentMethodConfig);
        var details = new TriPaymentPromptDetails
        {
            InvoiceSettledConfirmationThreshold = config.InvoiceSettledConfirmationThreshold
        };

        context.Prompt.Destination = address;
        context.Prompt.Details = JObject.FromObject(details, Serializer);
        context.TrackedDestinations.Add(address);
        _logger.LogInformation("TRI invoice {InvoiceId} reserved address {Address}", invoice.Id, address);
    }

    public TriPaymentPromptDetails ParsePaymentMethodConfig(JToken config)
    {
        return config.ToObject<TriPaymentPromptDetails>(Serializer) ?? new TriPaymentPromptDetails();
    }

    object IPaymentMethodHandler.ParsePaymentMethodConfig(JToken config) => ParsePaymentMethodConfig(config);

    public TriPaymentPromptDetails ParsePaymentPromptDetails(JToken details)
    {
        return details.ToObject<TriPaymentPromptDetails>(Serializer) ?? new TriPaymentPromptDetails();
    }

    object IPaymentMethodHandler.ParsePaymentPromptDetails(JToken details) => ParsePaymentPromptDetails(details);

    public TriPaymentData ParsePaymentDetails(JToken details)
    {
        return details.ToObject<TriPaymentData>(Serializer)
               ?? throw new FormatException($"Invalid {nameof(TriPaymentData)}");
    }

    object IPaymentMethodHandler.ParsePaymentDetails(JToken details) => ParsePaymentDetails(details);
}
