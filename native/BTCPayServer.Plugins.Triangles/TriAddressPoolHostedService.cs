using System.Threading;
using System.Threading.Tasks;
using BTCPayServer.Plugins.Triangles.Configuration;
using BTCPayServer.Plugins.Triangles.Data;
using BTCPayServer.Plugins.Triangles.Services;
using Microsoft.Extensions.Hosting;
using Microsoft.Extensions.Logging;

namespace BTCPayServer.Plugins.Triangles;

/// <summary>
/// Keeps a small buffer of unused receiving addresses in the plugin's table, so an
/// invoice can always be given a fresh address even right after a restart.
/// </summary>
public class TriAddressPoolHostedService : BackgroundService
{
    public const int TargetFreeAddresses = 20;

    private readonly TriConfiguration _configuration;
    private readonly TriAddressPool _pool;
    private readonly ILogger<TriAddressPoolHostedService> _logger;

    public TriAddressPoolHostedService(
        TriConfiguration configuration,
        TriAddressPool pool,
        ILogger<TriAddressPoolHostedService> logger)
    {
        _configuration = configuration;
        _pool = pool;
        _logger = logger;
    }

    protected override async Task ExecuteAsync(CancellationToken stoppingToken)
    {
        while (!stoppingToken.IsCancellationRequested)
        {
            try
            {
                await RefillAsync(stoppingToken);
            }
            catch (Exception ex)
            {
                _logger.LogWarning(ex, "TRI address pool refill failed");
            }
            try
            {
                await Task.Delay(TimeSpan.FromSeconds(30), stoppingToken);
            }
            catch (TaskCanceledException)
            {
                break;
            }
        }
    }

    private async Task RefillAsync(CancellationToken ct)
    {
        var item = _configuration.Get("TRI");
        if (item?.DaemonRpcUri is null)
        {
            return;
        }
        var free = await _pool.FreeCountAsync(ct);
        if (free >= TargetFreeAddresses)
        {
            return;
        }
        using var rpc = new TriRpcClient(item.DaemonRpcUri, item.Username, item.Password);
        var missing = TargetFreeAddresses - free;
        for (var i = 0; i < missing; i++)
        {
            ct.ThrowIfCancellationRequested();
            var address = await rpc.GetNewAddressAsync(ct);
            await _pool.AddAsync(address, ct);
        }
        _logger.LogInformation("TRI address pool refilled: {Missing} new addresses ({Free} free)", missing, await _pool.FreeCountAsync(ct));
    }
}
