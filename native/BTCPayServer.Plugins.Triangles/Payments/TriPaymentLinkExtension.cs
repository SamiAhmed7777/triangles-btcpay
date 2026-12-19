using System.Globalization;
using BTCPayServer.Payments;
using BTCPayServer.Services.Invoices;
using Microsoft.AspNetCore.Mvc;

namespace BTCPayServer.Plugins.Triangles.Payments;

public class TriPaymentLinkExtension : IPaymentLinkExtension
{
    private readonly TriNetwork _network;

    public TriPaymentLinkExtension(PaymentMethodId paymentMethodId, TriNetwork network)
    {
        PaymentMethodId = paymentMethodId;
        _network = network;
    }

    public PaymentMethodId PaymentMethodId { get; }

    public string? GetPaymentLink(PaymentPrompt prompt, IUrlHelper? urlHelper)
    {
        var due = prompt.Calculate().Due;
        // Six decimals exactly: TRI has 6 (COIN = 1,000,000).
        return $"{_network.UriScheme}:{prompt.Destination}?amount={due.ToString("0.000000", CultureInfo.InvariantCulture)}";
    }
}
