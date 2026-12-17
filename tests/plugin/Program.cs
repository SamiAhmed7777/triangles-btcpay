using BTCPayServer.Abstractions.Contracts;
using BTCPayServer.Plugins.Triangles;
using Microsoft.Extensions.DependencyInjection;

static void Check(bool condition, string description)
{
    if (!condition) throw new InvalidOperationException(description);
}

IBTCPayServerPlugin plugin = new Plugin();
Check(plugin.Identifier == "BTCPayServer.Plugins.Triangles", "Unexpected plugin identifier");
var dependency = plugin.Dependencies.Single();
Check(dependency.Identifier == "BTCPayServer", "Wrong host dependency");
var condition = dependency.ParseCondition();
Check(condition.IsFulfilled(new Version(2, 5, 0)), "Pinned host rejected");
Check(!condition.IsFulfilled(new Version(2, 4, 0)), "Earlier host accepted");
Check(!condition.IsFulfilled(new Version(2, 6, 0)), "Untested host series accepted");

var services = new ServiceCollection();
plugin.Execute(services);
var descriptor = services.Single();
Check(descriptor.ServiceType == typeof(TriInvoicePolicy), "Unexpected service registration");
Check(descriptor.Lifetime == ServiceLifetime.Singleton, "Unexpected policy lifetime");
using var provider = services.BuildServiceProvider();
var policy = provider.GetRequiredService<TriInvoicePolicy>();
Check(ReferenceEquals(policy, provider.GetRequiredService<TriInvoicePolicy>()), "Policy not singleton");
Check(policy.ParseAmount("0.000001") == 1, "Resolved policy is incorrect");
Console.WriteLine("Native BTCPay host contract: 9 assertions passed. No payment handler registered.");
