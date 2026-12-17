using System.Numerics;
using System.Security.Cryptography;
using Triangles.InvoicePolicy;

var policy = new OfflineInvoicePolicy();
int passed = 0;
var address = FixtureAddress(1);
var block = new string('a', 64);
var output = new FixtureOutput(new string('1', 64), 0, address, 1_000_000, 9, block);
var canonical = new Dictionary<long, string> { [9] = block };

void Test(string name, Action test)
{
    test();
    passed++;
    Console.WriteLine("PASS " + name);
}
void Check(bool condition)
{
    if (!condition) throw new Exception("Assertion failed");
}
void Throws<T>(Action action) where T : Exception
{
    try { action(); }
    catch (T) { return; }
    throw new Exception("Expected " + typeof(T).Name);
}
EvidenceReview Review(IEnumerable<FixtureOutput> outputs, long tip = 10,
    IReadOnlyDictionary<long, string>? blocks = null, long depth = 2) =>
    policy.Review(address, 1_000_000, tip, blocks ?? canonical, outputs, depth);

void WithPool(Action<FixturePool, string> action)
{
    var directory = Directory.CreateTempSubdirectory("tri-fixtures-");
    var db = Path.Combine(directory.FullName, "fixture.sqlite");
    try
    {
        var pool = new FixturePool(db);
        pool.Initialize();
        action(pool, db);
        // This must work without garbage collection or ignored errors on Windows.
        File.Delete(db);
        Check(!File.Exists(db));
    }
    finally { directory.Delete(recursive: true); }
}

// These are deterministic synthetic hashes, not wallet-derived addresses. Never send funds.
static string FixtureAddress(byte index, byte version = 65)
{
    var raw = new byte[25];
    raw[0] = version;
    raw[20] = index;
    SHA256.HashData(SHA256.HashData(raw.AsSpan(0, 21))).AsSpan(0, 4).CopyTo(raw.AsSpan(21));
    var n = new BigInteger(raw, isUnsigned: true, isBigEndian: true);
    var result = "";
    while (n > 0)
    {
        n = BigInteger.DivRem(n, 58, out var digit);
        result = OfflineInvoicePolicy.Base58[(int)digit] + result;
    }
    return result;
}

Test("Exact units", () =>
{
    Check(policy.ParseAmount("0.000001") == 1);
    Check(policy.ParseAmount("1.000001") == 1_000_001);
    Check(policy.ParseAmount("2222222") == OfflineInvoicePolicy.MaxUnits);
    Check(policy.ParseAmount("12.34") == 12_340_000);
});
Test("Invalid amounts", () =>
{
    foreach (var bad in new string?[] { null, "0", "-1", "1e-6", "0.0000001", "2222222.000001",
               "1\n", " 1", "NaN", "١", "12345678", "1." })
        Throws<ArgumentException>(() => policy.ParseAmount(bad));
});
Test("Address fixture and checksum", () =>
{
    Check(policy.IsValidMainnetAddress(address));
    Check(policy.IsValidMainnetAddress("TWrw4PfBWQkanfBfEVrAhLkhjyJaMQLNE6"));
    Check(!policy.IsValidMainnetAddress(FixtureAddress(1, 111)));
    Check(!policy.IsValidMainnetAddress(address[..^1] + (address[^1] == '1' ? '2' : '1')));
});
Test("Reservation retry and restart", () => WithPool((pool, db) =>
{
    pool.Preload(address);
    Check(pool.Reserve("invoice-a", "1.0") == address);
    var reopened = new FixturePool(db);
    reopened.Initialize();
    Check(reopened.Reserve("invoice-a", "1.000000") == address);
    Throws<InvalidOperationException>(() => reopened.Reserve("invoice-a", "2"));
    Throws<InvalidOperationException>(() => reopened.Reserve("invoice-b", "1"));
}));
Test("Concurrent unique reservations", () => WithPool((pool, _) =>
{
    for (byte i = 1; i <= 16; i++) pool.Preload(FixtureAddress(i));
    var results = new string[16];
    Parallel.For(0, 16, i => results[i] = pool.Reserve(i.ToString(), "1"));
    Check(results.Distinct().Count() == 16);
}));
Test("Concurrent retry", () => WithPool((pool, _) =>
{
    for (byte i = 1; i <= 4; i++) pool.Preload(FixtureAddress(i));
    var results = new string[8];
    Parallel.For(0, 8, i => results[i] = pool.Reserve("same", "1"));
    Check(results.Distinct().Count() == 1);
}));
Test("Empty pool closes on error", () => WithPool((pool, _) =>
    Throws<InvalidOperationException>(() => pool.Reserve("empty", "1"))));
Test("Duplicate fixture closes on error", () => WithPool((pool, _) =>
{
    pool.Preload(address);
    Throws<Microsoft.Data.Sqlite.SqliteException>(() => pool.Preload(address));
}));
Test("Confirmed remains manual review", () =>
{
    var result = Review([output]);
    Check(result.ThresholdMet && result.Settlement == "manual-review-only");
});
Test("Mempool does not count", () =>
{
    var result = Review([output with { Height = null, BlockHash = null }]);
    Check(!result.ThresholdMet && result.PendingUnits == 1_000_000);
});
Test("Insufficient depth", () => Check(!Review([output], tip: 9).ThresholdMet));
Test("Reorganization retracts evidence", () =>
{
    Check(Review([output]).ThresholdMet);
    Check(!Review([output], blocks: new Dictionary<long, string> { [9] = new string('b', 64) }).ThresholdMet);
    Check(!Review([output], blocks: new Dictionary<long, string>()).ThresholdMet);
});
Test("Duplicate output counted once", () =>
{
    var partial = output with { Units = 600_000 };
    Check(Review([partial, partial]).ConfirmedUnits == 600_000);
});
Test("Conflicting duplicates rejected", () =>
    Throws<ArgumentException>(() => Review([output, output with { Units = 1 }])));
Test("Split payment", () =>
{
    var part = output with { Units = 500_000 };
    Check(Review([part, part with { Index = 1 }]).ThresholdMet);
});
Test("Wrong destination and staking ignored", () =>
{
    Check(!Review([output with { Address = FixtureAddress(2) }]).ThresholdMet);
    Check(!Review([output with { Kind = "coinstake" }]).ThresholdMet);
});
Test("Malformed block evidence rejected", () =>
{
    Throws<ArgumentException>(() => Review([output with { Height = 11 }]));
    Throws<ArgumentException>(() => Review([output with { BlockHash = null }]));
    Throws<ArgumentException>(() => Review([output with { Units = 0 }]));
});
Test("Aggregate bound and maximal tip", () =>
{
    Throws<ArgumentException>(() => Review([output with { Units = OfflineInvoicePolicy.MaxUnits },
        output with { Index = 1 }]));
    Check(Review([output], tip: long.MaxValue, depth: long.MaxValue - 9).ThresholdMet);
});

Console.WriteLine($"Passed {passed} native synthetic fixture tests.");
