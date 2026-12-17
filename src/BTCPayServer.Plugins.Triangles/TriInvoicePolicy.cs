using System.Globalization;
using System.Numerics;
using System.Security.Cryptography;
using System.Text.RegularExpressions;

namespace BTCPayServer.Plugins.Triangles;

// Offline normalized evidence only. This deliberately has no wallet or chain access.
public sealed record TriOutput(
    string TxId, uint Index, string Address, long Units, int? Height,
    string? BlockHash, string Kind = "regular");

public sealed record TriReview(long ConfirmedUnits, long PendingUnits, bool ThresholdMet)
{
    public string Settlement => "manual-review-only";
}

public sealed class TriInvoicePolicy
{
    public const long UnitsPerTri = 1_000_000;
    public const long MaxUnits = 2_222_222 * UnitsPerTri;
    public const string CryptoCode = "TRI";
    public const int MainnetP2Pkh = 65;

    private const string Alphabet = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz";
    private static readonly Regex AmountPattern = new(
        @"\A([0-9]{1,7})(?:\.([0-9]{1,6}))?\z", RegexOptions.CultureInvariant);
    private static readonly Regex HashPattern = new(
        @"\A[0-9a-f]{64}\z", RegexOptions.CultureInvariant);

    public long ParseAmount(string? text)
    {
        if (text is null || text.Length > 14)
            throw new FormatException("Expected an exact decimal TRI amount.");
        var match = AmountPattern.Match(text);
        if (!match.Success)
            throw new FormatException("Expected an exact decimal TRI amount.");
        var whole = long.Parse(match.Groups[1].Value, CultureInfo.InvariantCulture);
        var fraction = long.Parse(match.Groups[2].Value.PadRight(6, '0'), CultureInfo.InvariantCulture);
        var units = whole * UnitsPerTri + fraction;
        if (units <= 0 || units > MaxUnits)
            throw new FormatException("TRI amount outside range.");
        return units;
    }

    public bool ValidMainnetAddress(string? address)
    {
        if (address is null || address.Length != 34 || address[0] != 'T')
            return false;
        BigInteger value = BigInteger.Zero;
        foreach (var ch in address)
        {
            var digit = Alphabet.IndexOf(ch);
            if (digit < 0)
                return false;
            value = value * 58 + digit;
        }

        var data = value.ToByteArray(isUnsigned: true, isBigEndian: true);
        if (data.Length != 25 || data[0] != MainnetP2Pkh)
            return false;
        var checksum = SHA256.HashData(SHA256.HashData(data.AsSpan(0, 21)));
        return CryptographicOperations.FixedTimeEquals(checksum.AsSpan(0, 4), data.AsSpan(21, 4));
    }

    private static bool ValidHash(string? hash) => hash is { Length: 64 } && HashPattern.IsMatch(hash);

    // The caller must independently establish the canonical block map and output authenticity.
    // A positive threshold is NOT a payment approval; reorganizations can reverse it.
    public TriReview ReviewEvidence(
        string address, long amount, int tip, IReadOnlyDictionary<int, string> canonicalBlocks,
        IEnumerable<TriOutput> outputs, int requiredDepth)
    {
        if (!ValidMainnetAddress(address) || amount <= 0 || amount > MaxUnits)
            throw new ArgumentException("Invalid TRI quote.");
        if (tip < 0 || requiredDepth < 1)
            throw new ArgumentException("Invalid chain parameters.");
        ArgumentNullException.ThrowIfNull(canonicalBlocks);
        ArgumentNullException.ThrowIfNull(outputs);

        foreach (var (height, hash) in canonicalBlocks)
        {
            if (height < 0 || height > tip || !ValidHash(hash))
                throw new ArgumentException("Invalid canonical block map.");
        }

        var seen = new Dictionary<(string, uint), TriOutput>();
        long confirmed = 0;
        long pending = 0;
        foreach (var output in outputs)
        {
            if (output is null || !ValidHash(output.TxId) || output.Units <= 0 ||
                output.Units > MaxUnits ||
                output.Kind is not ("regular" or "coinbase" or "coinstake"))
                throw new ArgumentException("Invalid output evidence.");

            var key = (output.TxId, output.Index);
            if (seen.TryGetValue(key, out var previous))
            {
                if (previous != output)
                    throw new ArgumentException("Conflicting output observations.");
                continue;
            }
            seen.Add(key, output);

            var mempool = output.Height is null && output.BlockHash is null;
            if (!mempool && (output.Height is null || output.Height < 0 ||
                output.Height > tip || !ValidHash(output.BlockHash)))
                throw new ArgumentException("Invalid block evidence.");
            if (!string.Equals(output.Address, address, StringComparison.Ordinal) || output.Kind != "regular")
                continue;

            if (mempool)
                pending += output.Units;
            else
            {
                var height = output.Height!.Value;
                if (!canonicalBlocks.TryGetValue(height, out var hash) || hash != output.BlockHash)
                    continue;
                if ((long)tip - height + 1 >= requiredDepth)
                    confirmed += output.Units;
                else
                    pending += output.Units;
            }
            if (confirmed + pending > MaxUnits)
                throw new ArgumentException("Observations exceed the TRI supply bound.");
        }

        return new TriReview(confirmed, pending, confirmed >= amount);
    }
}
