using System;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;
using System.Text.Json;
using System.Threading;
using System.Threading.Tasks;
using BTCPayServer.Client.Models;
using BTCPayServer.Data;
using BTCPayServer.Events;
using BTCPayServer.Payments;
using BTCPayServer.Plugins.Triangles.Configuration;
using BTCPayServer.Plugins.Triangles.Payments;
using BTCPayServer.Plugins.Triangles.Services;
using BTCPayServer.Services.Invoices;
using Microsoft.Extensions.Hosting;
using Microsoft.Extensions.Logging;
using Newtonsoft.Json.Linq;
using Triangles.InvoicePolicy;

namespace BTCPayServer.Plugins.Triangles;

/// <summary>
/// Polls the TRI node for transactions paying an invoice address and records one
/// payment row per (txid, output index). Settlement is derived from the canonical
/// chain (getblockhash(height) must equal the block the tx claims), never from the
/// node's getreceivedbyaddress totals.
/// </summary>
public class TriListener : BackgroundService
{
    private const int PollSeconds = 10;
    private const decimal UnitsPerTri = 1_000_000m;

    private readonly InvoiceRepository _invoiceRepository;
    private readonly EventAggregator _eventAggregator;
    private readonly PaymentService _paymentService;
    private readonly PaymentMethodHandlerDictionary _handlers;
    private readonly TriConfiguration _configuration;
    private readonly ILogger<TriListener> _logger;

    public TriListener(
        InvoiceRepository invoiceRepository,
        EventAggregator eventAggregator,
        PaymentService paymentService,
        PaymentMethodHandlerDictionary handlers,
        TriConfiguration configuration,
        ILogger<TriListener> logger)
    {
        _invoiceRepository = invoiceRepository;
        _eventAggregator = eventAggregator;
        _paymentService = paymentService;
        _handlers = handlers;
        _configuration = configuration;
        _logger = logger;
    }

    protected override async Task ExecuteAsync(CancellationToken stoppingToken)
    {
        while (!stoppingToken.IsCancellationRequested)
        {
            try
            {
                await PollAsync(stoppingToken);
            }
            catch (OperationCanceledException) when (stoppingToken.IsCancellationRequested)
            {
                break;
            }
            catch (Exception ex)
            {
                _logger.LogWarning(ex, "TRI listener poll failed");
            }
            try
            {
                await Task.Delay(TimeSpan.FromSeconds(PollSeconds), stoppingToken);
            }
            catch (TaskCanceledException)
            {
                break;
            }
        }
    }

    private async Task PollAsync(CancellationToken ct)
    {
        var pmi = PaymentTypes.CHAIN.GetPaymentMethodId("TRI");
        if (!_handlers.TryGetValue(pmi, out var h))
        {
            return;
        }
        var handler = (TriPaymentMethodHandler)h;
        var item = _configuration.Get("TRI");
        if (item?.DaemonRpcUri is null)
        {
            return;
        }

        using var rpc = new TriRpcClient(item.DaemonRpcUri, item.Username, item.Password);
        long tip;
        try
        {
            tip = await rpc.GetBlockCountAsync(ct);
        }
        catch (TriRpcException)
        {
            return;
        }

        var monitored = await _invoiceRepository.GetMonitoredInvoices(pmi);
        var byId = monitored.ToDictionary(i => i.Id);

        // GetMonitoredInvoices stops returning an invoice once its payment is settled
        // and the invoice is complete, so a reorganization after settlement would never
        // be seen. Re-check recent invoices that carry a TRI payment (reorg window).
        try
        {
            var recent = await _invoiceRepository.GetInvoices(new InvoiceQuery
            {
                StartDate = DateTimeOffset.UtcNow.AddHours(-2),
                IncludeArchived = true,
                Take = 200
            });
            foreach (var inv in recent)
            {
                if (byId.ContainsKey(inv.Id))
                {
                    continue;
                }
                var p = inv.GetPaymentPrompt(pmi);
                if (p?.Destination is null || !p.Activated)
                {
                    continue;
                }
                if (!inv.GetPayments(false).Any(x => x.PaymentMethodId == pmi))
                {
                    continue;
                }
                byId[inv.Id] = inv;
            }
        }
        catch (Exception ex)
        {
            _logger.LogDebug(ex, "TRI listener recent-invoice scan failed");
        }

        foreach (var invoice in byId.Values)
        {
            var prompt = invoice.GetPaymentPrompt(pmi);
            if (prompt?.Destination is null || !prompt.Activated)
            {
                continue;
            }
            try
            {
                await CheckInvoiceAsync(invoice, prompt, pmi, handler, rpc, tip, ct);
            }
            catch (OperationCanceledException) when (ct.IsCancellationRequested)
            {
                throw;
            }
            catch (Exception ex)
            {
                _logger.LogWarning(ex, "TRI listener failed for invoice {InvoiceId}", invoice.Id);
            }
        }
    }

    private async Task CheckInvoiceAsync(
        InvoiceEntity invoice,
        PaymentPrompt prompt,
        PaymentMethodId pmi,
        TriPaymentMethodHandler handler,
        TriRpcClient rpc,
        long tip,
        CancellationToken ct)
    {
        var address = prompt.Destination!;
        var promptDetails = handler.ParsePaymentPromptDetails(prompt.Details);
        var required = promptDetails.InvoiceSettledConfirmationThreshold
                       ?? (invoice.SpeedPolicy == SpeedPolicy.HighSpeed ? 0 : 1);

        var existing = invoice.GetPayments(false)
            .Where(p => p.PaymentMethodId == pmi)
            .ToDictionary(p => p.Id, p => p);

        JsonElement txids;
        try
        {
            txids = await rpc.GetAddressTxIdsAsync(address, ct);
        }
        catch (TriRpcException)
        {
            return;
        }

        var seen = new HashSet<string>();
        var updated = new List<PaymentEntity>();
        var scanHealthy = true;

        // A malformed response is not an empty canonical address index.
        if (txids.ValueKind != JsonValueKind.Array)
        {
            return;
        }
        if (txids.ValueKind == JsonValueKind.Array)
        {
            foreach (var txe in txids.EnumerateArray())
            {
                var txid = txe.ValueKind == JsonValueKind.String ? txe.GetString() : null;
                if (string.IsNullOrEmpty(txid))
                {
                    scanHealthy = false;
                    continue;
                }
                JsonElement tx;
                try
                {
                    tx = await rpc.GetRawTransactionAsync(txid, ct);
                }
                catch (TriRpcException)
                {
                    scanHealthy = false;
                    continue;
                }

                var (blockHash, height, confirmations, state, blockOk) = await CanonicalBlockAsync(tx, rpc, tip, ct);
                if (!blockOk)
                {
                    scanHealthy = false;
                    continue; // Unavailable evidence must not downgrade a prior payment.
                }

                if (!tx.TryGetProperty("vout", out var vouts) || vouts.ValueKind != JsonValueKind.Array)
                {
                    scanHealthy = false;
                    continue;
                }
                foreach (var vout in vouts.EnumerateArray())
                {
                    if (!PaysTo(vout, address))
                    {
                        continue;
                    }
                    var index = vout.TryGetProperty("n", out var n) ? n.GetInt64() : 0;
                    var units = ParseUnits(vout);
                    if (units <= 0)
                    {
                        continue;
                    }
                    var id = $"{txid}#{index}";
                    seen.Add(id);

                    var details = new TriPaymentData
                    {
                        TransactionId = txid,
                        BlockHash = blockHash ?? string.Empty,
                        BlockHeight = height,
                        ConfirmationCount = confirmations,
                        OutputIndex = index,
                        AmountUnits = units,
                        InvoiceSettledConfirmationThreshold = promptDetails.InvoiceSettledConfirmationThreshold
                    };
                    var status = state == SettlementState.NonCanonicalBlock
                        ? PaymentStatus.Unaccounted
                        : SettlementDecision.CanSettle(state, confirmations, required)
                            ? PaymentStatus.Settled
                            : PaymentStatus.Processing;

                    if (existing.TryGetValue(id, out var prior))
                    {
                        var priorDetails = prior.GetDetails<TriPaymentData>(handler);
                        if (prior.Status != status || priorDetails?.ConfirmationCount != confirmations ||
                            priorDetails?.BlockHash != details.BlockHash)
                        {
                            prior.Status = status;
                            prior.Details = JToken.FromObject(details, handler.Serializer);
                            updated.Add(prior);
                        }
                    }
                    else
                    {
                        var paymentData = new PaymentData
                        {
                            Status = status,
                            Amount = units / UnitsPerTri,
                            Created = DateTimeOffset.UtcNow,
                            Id = id,
                            Currency = "TRI",
                            InvoiceDataId = invoice.Id
                        }.Set(invoice, handler, details);
                        var payment = await _paymentService.AddPayment(paymentData, new HashSet<string> { txid });
                        if (payment is not null)
                        {
                            _logger.LogInformation("TRI invoice {InvoiceId} received payment {Id} {Amount} TRI ({Confirmations} conf)",
                                invoice.Id, id, units / UnitsPerTri, confirmations);
                            await ReceivedPayment(invoice, payment);
                        }
                    }
                }
            }
        }

        // Anything recorded before that the chain no longer shows is retracted
        // (reorganization or dropped transaction) rather than silently kept.
        // Only when every lookup in this scan succeeded: a transient RPC error must
        // not read as "the chain no longer has this payment".
        if (scanHealthy)
        {
            foreach (var (id, prior) in existing)
            {
                if (seen.Contains(id))
                {
                    continue;
                }
                if (prior.Status != PaymentStatus.Unaccounted)
                {
                    prior.Status = PaymentStatus.Unaccounted;
                    updated.Add(prior);
                }
            }
        }

        if (updated.Count > 0)
        {
            await _paymentService.UpdatePayments(updated);
        }

        // The host's watcher does not reopen Settled invoices. Re-read persisted
        // accounting (including other payment methods) before reopening a naturally
        // settled invoice whose TRI evidence is no longer sufficiently confirmed.
        // Retry this reconciliation even when the invalidated row was already saved
        // by a previous poll before an interrupted invoice-status update.
        var reopened = false;
        if (scanHealthy && existing.Values.Any(p => p.Status != PaymentStatus.Settled))
        {
            var current = await _invoiceRepository.GetInvoice(invoice.Id, true);
            if (current is { Status: InvoiceStatus.Settled } &&
                current.ExceptionStatus != InvoiceExceptionStatus.Marked)
            {
                // Match BTCPay InvoiceWatcher's actual confirmation accounting,
                // rather than treating any surviving payment row as sufficient.
                var unconfirmedPaid = current.GetPayments(false)
                    .Where(p => p.Status == PaymentStatus.Processing)
                    .Sum(p => p.InvoicePaidAmount.Net);
                if (current.MinimumNetDue + unconfirmedPaid > 0.0m)
                {
                    // Return to Processing and let the host handle underpayment,
                    // expiry and reconfirmation. Do not override manually marked,
                    // Invalid, Expired, or otherwise unrelated invoices.
                    current.Status = InvoiceStatus.Processing;
                    await _invoiceRepository.UpdateInvoiceStatus(current.Id, current.GetInvoiceState());
                    _eventAggregator.Publish(new InvoiceDataChangedEvent(current));
                    reopened = true;
                }
            }
        }
        if (updated.Count > 0 || reopened)
        {
            _eventAggregator.Publish(new InvoiceNeedUpdateEvent(invoice.Id));
        }
    }

    private static async Task<(string? BlockHash, long Height, int Confirmations, SettlementState State, bool Ok)> CanonicalBlockAsync(
        JsonElement tx, TriRpcClient rpc, long tip, CancellationToken ct)
    {
        if (!tx.TryGetProperty("blockhash", out var bh) || bh.ValueKind != JsonValueKind.String)
        {
            return (null, 0, 0, SettlementState.Mempool, true);
        }
        var blockHash = bh.GetString();
        if (string.IsNullOrEmpty(blockHash))
        {
            return (null, 0, 0, SettlementState.Mempool, true);
        }
        try
        {
            var block = await rpc.GetBlockAsync(blockHash, ct);
            if (!block.TryGetProperty("height", out var h) || h.ValueKind != JsonValueKind.Number)
            {
                return (blockHash, 0, 0, SettlementState.Unknown, false);
            }
            var height = h.GetInt64();
            if (height < 0 || height > tip)
            {
                return (blockHash, height, 0, SettlementState.Unknown, false);
            }
            var canonicalHash = await rpc.GetBlockHashAsync(height, ct);
            if (!string.Equals(canonicalHash, blockHash, StringComparison.OrdinalIgnoreCase))
            {
                return (blockHash, height, 0, SettlementState.NonCanonicalBlock, true);
            }
            var confirmations = (int)Math.Max(0, tip - height + 1);
            return (blockHash, height, confirmations, SettlementState.CanonicalBlock, true);
        }
        catch (TriRpcException)
        {
            return (blockHash, 0, 0, SettlementState.Unknown, false);
        }
    }

    private static bool PaysTo(JsonElement vout, string address)
    {
        if (!vout.TryGetProperty("scriptPubKey", out var spk) || spk.ValueKind != JsonValueKind.Object)
        {
            return false;
        }
        if (spk.TryGetProperty("addresses", out var addrs) && addrs.ValueKind == JsonValueKind.Array)
        {
            foreach (var a in addrs.EnumerateArray())
            {
                if (a.ValueKind == JsonValueKind.String &&
                    string.Equals(a.GetString(), address, StringComparison.Ordinal))
                {
                    return true;
                }
            }
        }
        if (spk.TryGetProperty("address", out var single) && single.ValueKind == JsonValueKind.String)
        {
            return string.Equals(single.GetString(), address, StringComparison.Ordinal);
        }
        return false;
    }

    private static long ParseUnits(JsonElement vout)
    {
        if (!vout.TryGetProperty("value", out var value))
        {
            return 0;
        }
        // The node serialises the value as a decimal JSON number in whole coins.
        // Parse the raw token text as decimal (not double) and scale to units.
        var raw = value.ValueKind == JsonValueKind.Number ? value.GetRawText() : null;
        if (raw is null || !decimal.TryParse(raw, NumberStyles.Number, CultureInfo.InvariantCulture, out var coins))
        {
            return 0;
        }
        return (long)decimal.Round(coins * UnitsPerTri, 0, MidpointRounding.AwayFromZero);
    }

    private async Task ReceivedPayment(InvoiceEntity invoice, PaymentEntity payment)
    {
        var prompt = invoice.GetPaymentPrompt(payment.PaymentMethodId);
        if (prompt is not null && prompt.Activated && prompt.Destination == payment.Destination)
        {
            invoice = await _invoiceRepository.GetInvoice(invoice.Id) ?? invoice;
        }
        _eventAggregator.Publish(new InvoiceEvent(invoice, InvoiceEvent.ReceivedPayment) { Payment = payment });
    }
}
