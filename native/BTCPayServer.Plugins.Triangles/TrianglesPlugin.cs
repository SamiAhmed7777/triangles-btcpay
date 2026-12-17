using BTCPayServer.Abstractions.Contracts;
using BTCPayServer.Abstractions.Models;
using Microsoft.Extensions.DependencyInjection;
using Triangles.InvoicePolicy;

namespace BTCPayServer.Plugins.Triangles;

// Build-time integration with BTCPay v2.5.0. No payment method, network,
// wallet, listener, merchant address provider or settlement service is registered.
public sealed class TrianglesPlugin : BaseBTCPayServerPlugin
{
    public override Version Version => new(0, 1, 0);
    public override IBTCPayServerPlugin.PluginDependency[] Dependencies { get; } =
    [
        new() { Identifier = "BTCPayServer", Condition = ">=2.5.0" }
    ];

    public override void Execute(IServiceCollection services)
    {
        services.AddSingleton<OfflineInvoicePolicy>();
    }
}
