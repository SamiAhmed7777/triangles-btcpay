namespace BTCPayServer.Plugins.Triangles;

/// <summary>
/// Cryptographic Triangles (TRI) as a BTCPay chain payment method.
/// 6 decimals (COIN = 1,000,000 in triangles_v5 src/util.h).
/// </summary>
public class TriNetwork : BTCPayNetworkBase
{
    public string UriScheme { get; set; } = "triangles";
    public int MaxTrackedConfirmation { get; set; } = 10;
}
