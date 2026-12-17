using System.Buffers.Binary;
using System.Numerics;
using System.Security.Cryptography;
using System.Text.Json;

namespace Triangles.InvoicePolicy;

// Offline adapter for classic v6.2.6.8 transaction serialization and getblock
// verbosity 1 results. It never contacts a node or establishes chain authenticity.
public sealed class ClassicTransactionEvidence
{
    private const int MaxTransactionBytes = 1_000_000;
    private const int MaxBlockJsonChars = 8_000_000;
    private readonly OfflineInvoicePolicy policy = new();

    // canonicalHash/height must come from a separately verified, stable chain
    // snapshot. A JSON block's claimed confirmations are intentionally ignored.
    public IReadOnlyList<FixtureOutput> NormalizeConfirmed(
        string recipient, string expectedTxId, string rawHex,
        long height, string canonicalHash, string blockJson)
    {
        if (!policy.IsValidMainnetAddress(recipient) || height < 0 ||
            !IsHash(expectedTxId) || !IsHash(canonicalHash))
            throw new ArgumentException("Invalid evidence request");
        if (rawHex is null || rawHex.Length == 0 || rawHex.Length > MaxTransactionBytes * 2 ||
            rawHex.Length % 2 != 0)
            throw new ArgumentException("Invalid transaction size");
        if (blockJson is null || blockJson.Length > MaxBlockJsonChars)
            throw new ArgumentException("Invalid block fixture size");

        byte[] raw = Convert.FromHexString(rawHex);
        var digest = SHA256.HashData(SHA256.HashData(raw));
        Array.Reverse(digest);
        if (!Convert.ToHexString(digest).Equals(expectedTxId, StringComparison.OrdinalIgnoreCase))
            throw new ArgumentException("Transaction ID does not match serialized bytes");

        using var block = JsonDocument.Parse(blockJson);
        var blockHash = Required(block.RootElement, "hash");
        var blockHeight = Required(block.RootElement, "height");
        var txIds = Required(block.RootElement, "tx");
        if (blockHash.ValueKind != JsonValueKind.String || blockHash.GetString() != canonicalHash ||
            blockHeight.ValueKind != JsonValueKind.Number || !blockHeight.TryGetInt64(out var observedHeight) ||
            observedHeight != height || txIds.ValueKind != JsonValueKind.Array)
            throw new ArgumentException("Block does not match canonical reference");

        var members = new HashSet<string>(StringComparer.Ordinal);
        foreach (var txId in txIds.EnumerateArray())
        {
            if (txId.ValueKind != JsonValueKind.String || !IsHash(txId.GetString()) ||
                !members.Add(txId.GetString()!))
                throw new ArgumentException("Malformed block transaction list");
        }
        if (!members.Contains(expectedTxId))
            throw new ArgumentException("Transaction is not in reference block");

        var script = RecipientScript(recipient);
        var reader = new TransactionReader(raw);
        if (reader.UInt32() != 1)
            throw new ArgumentException("Unsupported classic transaction version");
        _ = reader.UInt32(); // nTime, NOT part of confirmation depth

        int inputs = reader.Count(41);
        if (inputs == 0) throw new ArgumentException("Transaction has no inputs");
        bool coinbase = false;
        for (int i = 0; i < inputs; i++)
        {
            var previousHash = reader.Bytes(32);
            var previousIndex = reader.UInt32();
            bool nullHash = true;
            foreach (var b in previousHash) nullHash &= b == 0;
            bool nullOutpoint = nullHash && previousIndex == uint.MaxValue;
            if (nullOutpoint && inputs != 1)
                throw new ArgumentException("Unexpected null input in regular transaction");
            coinbase |= nullOutpoint;
            reader.Bytes(reader.Count(1));
            _ = reader.UInt32(); // sequence
        }

        int outputs = reader.Count(9);
        if (outputs == 0) throw new ArgumentException("Transaction has no outputs");
        bool coinstake = false;
        long total = 0;
        var matches = new List<FixtureOutput>();
        for (int i = 0; i < outputs; i++)
        {
            long units = reader.Int64();
            var outputScript = reader.Bytes(reader.Count(1));
            if (units < 0 || units > OfflineInvoicePolicy.MaxUnits ||
                units > OfflineInvoicePolicy.MaxUnits - total)
                throw new ArgumentException("Transaction value outside TRI range");
            total += units;

            // Classic IsCoinStake: non-null input and first empty output (0, empty script).
            if (i == 0) coinstake = !coinbase && outputs >= 2 && units == 0 && outputScript.IsEmpty;
            if (units > 0 && outputScript.SequenceEqual(script))
                matches.Add(new FixtureOutput(expectedTxId, (uint)i, recipient, units, height, canonicalHash));
        }
        _ = reader.UInt32(); // nLockTime
        if (!reader.Done) throw new ArgumentException("Trailing transaction bytes");

        // Mining and staking rewards are not ordinary invoice payments.
        return coinbase || coinstake ? Array.Empty<FixtureOutput>() : matches;
    }

    private static bool IsHash(string? value) => value is { Length: 64 } &&
        value.All(ch => ch is >= '0' and <= '9' or >= 'a' and <= 'f');

    private static JsonElement Required(JsonElement element, string key)
    {
        if (element.ValueKind != JsonValueKind.Object) throw new ArgumentException("Expected block object");
        JsonElement result = default;
        bool found = false;
        foreach (var property in element.EnumerateObject())
        {
            if (!property.NameEquals(key)) continue;
            if (found) throw new ArgumentException("Duplicate block field");
            result = property.Value;
            found = true;
        }
        return found ? result : throw new ArgumentException("Missing block field");
    }

    private static byte[] RecipientScript(string address)
    {
        // Address was already validated. Extract only the canonical HASH160 bytes.
        BigInteger n = BigInteger.Zero;
        foreach (char digit in address) n = n * 58 + OfflineInvoicePolicy.Base58.IndexOf(digit);
        var decoded = n.ToByteArray(isUnsigned: true, isBigEndian: true);
        var script = new byte[25];
        script[0] = 0x76;
        script[1] = 0xa9;
        script[2] = 0x14;
        decoded.AsSpan(1, 20).CopyTo(script.AsSpan(3));
        script[23] = 0x88;
        script[24] = 0xac;
        return script;
    }

    private ref struct TransactionReader
    {
        private ReadOnlySpan<byte> remaining;
        public TransactionReader(ReadOnlySpan<byte> bytes) => remaining = bytes;
        public bool Done => remaining.IsEmpty;

        public ReadOnlySpan<byte> Bytes(int count)
        {
            if (count < 0 || count > remaining.Length)
                throw new ArgumentException("Truncated transaction");
            var result = remaining[..count];
            remaining = remaining[count..];
            return result;
        }

        public uint UInt32() => BinaryPrimitives.ReadUInt32LittleEndian(Bytes(4));
        public long Int64() => BinaryPrimitives.ReadInt64LittleEndian(Bytes(8));

        // A minimally encoded CompactSize, additionally bounded by remaining bytes.
        public int Count(int minimumBytes)
        {
            var marker = Bytes(1)[0];
            ulong value = marker switch
            {
                253 => BinaryPrimitives.ReadUInt16LittleEndian(Bytes(2)),
                254 => UInt32(),
                255 => BinaryPrimitives.ReadUInt64LittleEndian(Bytes(8)),
                _ => marker
            };
            if ((marker == 253 && value < 253) ||
                (marker == 254 && value <= ushort.MaxValue) ||
                (marker == 255 && value <= uint.MaxValue) ||
                value > (ulong)(remaining.Length / minimumBytes))
                throw new ArgumentException("Invalid CompactSize");
            return (int)value;
        }
    }
}
