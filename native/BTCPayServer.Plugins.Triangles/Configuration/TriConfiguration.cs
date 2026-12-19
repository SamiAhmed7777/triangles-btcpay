namespace BTCPayServer.Plugins.Triangles.Configuration;

public class TriConfigurationItem
{
    public Uri? DaemonRpcUri { get; set; }
    public string? Username { get; set; }
    public string? Password { get; set; }
    public string? WalletName { get; set; }
}

public class TriConfiguration
{
    public Dictionary<string, TriConfigurationItem> Items { get; } = new();

    public TriConfigurationItem? Get(string cryptoCode)
    {
        return Items.TryGetValue(cryptoCode, out var item) ? item : null;
    }
}
