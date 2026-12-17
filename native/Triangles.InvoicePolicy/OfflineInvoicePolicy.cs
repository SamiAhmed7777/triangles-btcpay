using System.Globalization;
using System.Numerics;
using System.Security.Cryptography;
using System.Text.RegularExpressions;

namespace Triangles.InvoicePolicy;

// Synthetic, normalized evidence only. This is not raw node data or permission to settle.
public sealed record FixtureOutput(string TxId, uint Index, string Address, long Units,
    long? Height, string? BlockHash, string Kind = "regular");

public sealed record EvidenceReview(long ConfirmedUnits, long PendingUnits, bool ThresholdMet)
{
    public string Settlement => "manual-review-only";
}

public sealed class OfflineInvoicePolicy
{
    public const long Scale = 1_000_000;
    public const long MaxUnits = 2_222_222 * Scale;
    public const string Base58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz";
    private static readonly Regex AmountPattern = new(@"\A([0-9]{1,7})(?:\.([0-9]{1,6}))?\z",
        RegexOptions.CultureInvariant | RegexOptions.NonBacktracking);
    private static readonly Regex HashPattern = new(@"\A[0-9a-f]{64}\z",
        RegexOptions.CultureInvariant | RegexOptions.NonBacktracking);

    public long ParseAmount(string? text)
    {
        var match = text is null ? Match.Empty : AmountPattern.Match(text);
        if (!match.Success)
            throw new ArgumentException("Invalid decimal amount", nameof(text));
        var units = long.Parse(match.Groups[1].Value, CultureInfo.InvariantCulture) * Scale
                  + long.Parse(match.Groups[2].Value.PadRight(6, '0'), CultureInfo.InvariantCulture);
        if (units <= 0 || units > MaxUnits)
            throw new ArgumentOutOfRangeException(nameof(text), "Amount outside range");
        return units;
    }

    public bool IsValidMainnetAddress(string? address)
    {
        if (address is null || address.Length != 34 || address[0] != 'T')
            return false;
        BigInteger n = BigInteger.Zero;
        foreach (var ch in address)
        {
            var digit = Base58.IndexOf(ch);
            if (digit < 0) return false;
            n = n * 58 + digit;
        }
        var data = n.ToByteArray(isUnsigned: true, isBigEndian: true);
        if (data.Length != 25 || data[0] != 65)
            return false;
        var checksum = SHA256.HashData(SHA256.HashData(data.AsSpan(0, 21)));
        return CryptographicOperations.FixedTimeEquals(checksum.AsSpan(0, 4), data.AsSpan(21, 4));
    }

    public EvidenceReview Review(string address, long amount, long tip,
        IReadOnlyDictionary<long, string> canonicalBlocks, IEnumerable<FixtureOutput> outputs, long requiredDepth)
    {
        if (!IsValidMainnetAddress(address) || amount <= 0 || amount > MaxUnits)
            throw new ArgumentException("Invalid quote");
        if (tip < 0 || requiredDepth < 1)
            throw new ArgumentException("Invalid chain parameters");

        Dictionary<(string, uint), FixtureOutput> seen = new();
        long confirmed = 0, pending = 0;
        foreach (var output in outputs)
        {
            if (output is null || output.TxId is null || !HashPattern.IsMatch(output.TxId) ||
                output.Units <= 0 || output.Units > MaxUnits)
                throw new ArgumentException("Invalid output");

            var key = (output.TxId, output.Index);
            if (seen.TryGetValue(key, out var prior))
            {
                if (prior != output) throw new ArgumentException("Conflicting observations");
                continue;
            }
            seen.Add(key, output);
            if (output.Address != address || output.Kind != "regular") continue;

            if (output.Height is null && output.BlockHash is null)
                pending += output.Units;
            else if (output.Height is long height && height >= 0 && height <= tip &&
                     output.BlockHash is string hash && HashPattern.IsMatch(hash))
            {
                if (!canonicalBlocks.TryGetValue(height, out var canonical) || canonical != hash)
                    continue;
                // Compare without adding 1 to a potentially maximal integer tip.
                if (tip - height >= requiredDepth - 1) confirmed += output.Units;
                else pending += output.Units;
            }
            else throw new ArgumentException("Invalid block evidence");

            if (confirmed + pending > MaxUnits)
                throw new ArgumentException("Observations exceed supply bound");
        }
        return new EvidenceReview(confirmed, pending, confirmed >= amount);
    }
}
