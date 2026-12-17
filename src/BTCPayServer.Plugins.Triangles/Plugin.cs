using BTCPayServer.Abstractions.Contracts;
using BTCPayServer.Abstractions.Models;
using Microsoft.Extensions.DependencyInjection;

namespace BTCPayServer.Plugins.Triangles;

// Development entry point. No network, payment method, endpoints or background
// processing are registered until isolated daemon evidence and allocation exist.
public sealed class Plugin : BaseBTCPayServerPlugin
{
    public override IBTCPayServerPlugin.PluginDependency[] Dependencies { get; } =
    {
        new IBTCPayServerPlugin.PluginDependency
        {
            Identifier = nameof(BTCPayServer),
            Condition = ">=2.5.0 && <2.6.0"
        }
    };

    public override void Execute(IServiceCollection services)
    {
        services.AddSingleton<TriInvoicePolicy>();
    }
}
