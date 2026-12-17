using BTCPayServer.Plugins.Triangles;
using System.Numerics;
using System.Security.Cryptography;

var policy = new TriInvoicePolicy();
int cases = 0;

void Check(bool success, string message)
{
    if (!success)
        throw new Exception(message);
    cases++;
}

void Reject<T>(Action action, string message) where T : Exception
{
    try { action(); }
    catch (T) { cases++; return; }
    throw new Exception(message);
}

foreach (var (text, expected) in new (string, long)[]
{
    ("0.000001", 1), ("1.000001", 1_000_001), ("2222222", TriInvoicePolicy.MaxUnits),
    ("12.34", 12_340_000), ("1.000000", 1_000_000), ("0000001", 1_000_000)
})
    Check(policy.ParseAmount(text) == expected, $"Incorrect amount {text}");

foreach (var bad in new string?[]
{
    null, "", "0", "-1", "1e-6", "0.0000001", "2222222.000001", "1\n", " 1",
    "NaN", "١", "1.", "+1", "00000001", "1,0", "2222223"
})
    Reject<FormatException>(() => policy.ParseAmount(bad), $"Accepted malformed amount {bad}");

const string alphabet = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz";
string Fixture(int i, byte version = 65, int payloadSize = 20)
{
    var payload = new byte[1 + payloadSize];
    payload[0] = version;
    payload[^1] = (byte)i;
    var checksum = SHA256.HashData(SHA256.HashData(payload));
    var bytes = payload.Concat(checksum.Take(4)).ToArray();
    BigInteger n = new(bytes, isUnsigned: true, isBigEndian: true);
    var result = "";
    while (n > 0)
    {
        n = BigInteger.DivRem(n, 58, out var digit);
        result = alphabet[(int)digit] + result;
    }
    foreach (var b in bytes)
    {
        if (b != 0) break;
        result = "1" + result;
    }
    return result;
}

Check(policy.ValidMainnetAddress("TWrw4PfBWQkanfBfEVrAhLkhjyJaMQLNE6"), "SDK current fixture rejected");
Check(policy.ValidMainnetAddress("TDrHzzu8pwHh1i4p2UwCFcQi3ktsBXpDDy"), "SDK legacy fixture rejected");
Check(!policy.ValidMainnetAddress(null), "null accepted");
Check(!policy.ValidMainnetAddress("T" + new string('0', 33)), "invalid alphabet accepted");
for (int i = 0; i < 256; i++)
{
    var address = Fixture(i);
    Check(policy.ValidMainnetAddress(address), "synthetic mainnet address rejected");
    Check(!policy.ValidMainnetAddress(address[..^1] + (address[^1] == '1' ? '2' : '1')), "invalid checksum accepted");
    Check(!policy.ValidMainnetAddress(Fixture(i, 111)), "testnet accepted");
    Check(!policy.ValidMainnetAddress(Fixture(i, 28)), "P2SH accepted by P2PKH-only policy");
    Check(!policy.ValidMainnetAddress(Fixture(i, 65, 19)), "short payload accepted");
    Check(!policy.ValidMainnetAddress(Fixture(i, 65, 21)), "long payload accepted");
}

var recipient = Fixture(1);
var block = new string('a', 64);
var tx = new TriOutput(new string('1', 64), 0, recipient, 1_000_000, 9, block);
var canonical = new Dictionary<int, string> { [9] = block };
TriReview Review(IEnumerable<TriOutput> outputs, int tip = 10,
    IReadOnlyDictionary<int, string>? blocks = null, int depth = 2) =>
    policy.ReviewEvidence(recipient, 1_000_000, tip, blocks ?? canonical, outputs, depth);

var result = Review(new[] { tx });
Check(result == new TriReview(1_000_000, 0, true), "confirmed evidence incorrect");
Check(result.Settlement == "manual-review-only", "settlement must require manual review");
Check(Review(new[] { tx with { Height = null, BlockHash = null } }) ==
    new TriReview(0, 1_000_000, false), "mempool counted confirmed");
Check(Review(new[] { tx }, tip: 9) == new TriReview(0, 1_000_000, false), "insufficient depth counted");
Check(Review(new[] { tx }, blocks: new Dictionary<int, string> { [9] = new string('b', 64) }) ==
    new TriReview(0, 0, false), "reorg did not retract evidence");
Check(Review(new[] { tx }, blocks: new Dictionary<int, string>()) ==
    new TriReview(0, 0, false), "missing canonical block accepted");

var half = tx with { Units = 500_000 };
Check(Review(new[] { half, half }) == new TriReview(500_000, 0, false), "duplicate counted");
Check(Review(new[] { half, half with { Index = 1 } }).ThresholdMet, "split payment not recognized");
Check(!Review(new[] { tx with { Address = Fixture(2) } }).ThresholdMet, "wrong destination counted");
Check(!Review(new[] { tx with { Kind = "coinstake" } }).ThresholdMet, "staking counted");
Check(!Review(new[] { tx with { Kind = "coinbase" } }).ThresholdMet, "coinbase counted");
Reject<ArgumentException>(() => Review(new[] { tx, tx with { Units = 1 } }), "conflict accepted");
Reject<ArgumentException>(() => Review(new[] { tx with { Height = 11 } }), "future height accepted");
Reject<ArgumentException>(() => Review(new[] { tx with { BlockHash = null } }), "missing block accepted");
Reject<ArgumentException>(() => Review(new[] { tx with { TxId = "bad" } }), "invalid txid accepted");
Reject<ArgumentException>(() => Review(new[] { tx with { Units = 0 } }), "zero output accepted");
Reject<ArgumentException>(() => Review(new[] { tx with { Kind = "unknown" } }), "unknown output kind accepted");
Reject<ArgumentException>(() => Review(new[] { tx with { Units = TriInvoicePolicy.MaxUnits }, tx with { Index = 1 } }), "supply exceeded");
Reject<ArgumentException>(() => Review(new[] { tx }, depth: 0), "zero depth accepted");
Reject<ArgumentException>(() => Review(new[] { tx }, blocks: new Dictionary<int, string> { [9] = "bad" }), "invalid canonical map accepted");

Console.WriteLine($"TRI native policy: {cases} assertions passed; no network or payment operations.");
