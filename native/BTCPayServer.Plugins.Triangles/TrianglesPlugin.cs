using System;
using BTCPayServer.Abstractions.Contracts;
using BTCPayServer.Abstractions.Models;
using BTCPayServer.Configuration;
using BTCPayServer.Hosting;
using BTCPayServer.Payments;
using BTCPayServer.Plugins.Triangles.Configuration;
using BTCPayServer.Plugins.Triangles.Data;
using BTCPayServer.Plugins.Triangles.Payments;
using Microsoft.Extensions.Configuration;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.Logging;
using Triangles.InvoicePolicy;

namespace BTCPayServer.Plugins.Triangles;

public sealed class TrianglesPlugin : BaseBTCPayServerPlugin
{
    public override Version Version => new(0, 2, 2);

    public override IBTCPayServerPlugin.PluginDependency[] Dependencies { get; } =
    [
        new() { Identifier = "BTCPayServer", Condition = ">=2.5.0" }
    ];

    public override void Execute(IServiceCollection services)
    {
        var network = new TriNetwork
        {
            CryptoCode = "TRI",
            DisplayName = "Triangles",
            Divisibility = 6,
            CryptoImagePath = "triangles.svg",
            UriScheme = "triangles",
            // No exchange lists TRI. A fixed default keeps fiat invoices working for a
            // store that has not set its own rate rule; a store can override TRI_<CCY>.
            DefaultRateRules =
            [
                "TRI_USD = 0.05",
                "TRI_BTC = TRI_USD / BTC_USD"
            ]
        };
        var pmi = PaymentTypes.CHAIN.GetPaymentMethodId(network.CryptoCode);
        services.AddDefaultPrettyName(pmi, network.DisplayName);
        services.AddBTCPayNetwork(network);

        services.AddSingleton(ConfigureTri);
        services.AddSingleton<TriAddressPool>();
        services.AddSingleton(provider =>
            (IPaymentMethodHandler)ActivatorUtilities.CreateInstance(provider, typeof(TriPaymentMethodHandler), network));
        services.AddSingleton(provider =>
            (IPaymentLinkExtension)ActivatorUtilities.CreateInstance(provider, typeof(TriPaymentLinkExtension), network, pmi));
        services.AddSingleton(provider =>
            (ICheckoutModelExtension)ActivatorUtilities.CreateInstance(provider, typeof(TriCheckoutModelExtension), network, pmi));
        services.AddPluginDbContext<TriDbContext>();
        services.AddHostedService<TriAddressPoolHostedService>();
        services.AddHostedService<TriListener>();
        services.AddSingleton<OfflineInvoicePolicy>();
        services.AddUIExtension("store-category-nav", "/Views/NavExtension.cshtml");
    }

    private static TriConfiguration ConfigureTri(IServiceProvider serviceProvider)
    {
        var configuration = serviceProvider.GetRequiredService<IConfiguration>();
        var logger = serviceProvider.GetRequiredService<ILogger<TrianglesPlugin>>();
        var result = new TriConfiguration();

        var daemonUri = configuration.GetOrDefault<Uri?>("BTCPAY_TRI_DAEMON_URI", null);
        var username = configuration.GetOrDefault<string?>("BTCPAY_TRI_DAEMON_USERNAME", null);
        var password = configuration.GetOrDefault<string?>("BTCPAY_TRI_DAEMON_PASSWORD", null);
        var wallet = configuration.GetOrDefault<string?>("BTCPAY_TRI_WALLET_NAME", null);

        if (daemonUri is null)
        {
            logger.LogWarning("BTCPAY_TRI_DAEMON_URI is not configured; TRI payments are disabled");
            return result;
        }

        result.Items["TRI"] = new TriConfigurationItem
        {
            DaemonRpcUri = daemonUri,
            Username = username,
            Password = password,
            WalletName = wallet
        };
        logger.LogInformation("TRI node configured at {Uri}", daemonUri);
        return result;
    }
}
