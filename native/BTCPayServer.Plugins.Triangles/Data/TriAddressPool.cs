using System.Data;
using Microsoft.EntityFrameworkCore;

namespace BTCPayServer.Plugins.Triangles.Data;

/// <summary>
/// Durable, concurrency-safe invoice -> address allocation.
/// Addresses are pre-generated from the node wallet into the Addresses table;
/// reserving one is a single UPDATE ... FOR UPDATE SKIP LOCKED statement, and the
/// unique index on InvoiceId makes a second reservation for the same invoice
/// impossible. A restart finds the reservation still in the table.
/// </summary>
public class TriAddressPool(IDbContextFactory<TriDbContext> dbFactory)
{
    public async Task<string?> ReserveAsync(string invoiceId, CancellationToken ct = default)
    {
        await using var db = await dbFactory.CreateDbContextAsync(ct);
        var existing = await db.Addresses.AsNoTracking()
            .FirstOrDefaultAsync(a => a.InvoiceId == invoiceId, ct);
        if (existing is not null)
        {
            return existing.Address;
        }

        try
        {
            var conn = db.Database.GetDbConnection();
            if (conn.State != ConnectionState.Open)
            {
                await conn.OpenAsync(ct);
            }
            await using var cmd = conn.CreateCommand();
            cmd.CommandText = """
                UPDATE "TrianglesPlugin"."Addresses"
                SET "InvoiceId" = @invoice, "ReservedAt" = now()
                WHERE "Id" = (
                    SELECT "Id" FROM "TrianglesPlugin"."Addresses"
                    WHERE "InvoiceId" IS NULL
                    ORDER BY "Id"
                    FOR UPDATE SKIP LOCKED
                    LIMIT 1)
                RETURNING "Address"
                """;
            var p = cmd.CreateParameter();
            p.ParameterName = "invoice";
            p.Value = invoiceId;
            cmd.Parameters.Add(p);
            var result = await cmd.ExecuteScalarAsync(ct);
            if (result is string address)
            {
                return address;
            }
            return null;
        }
        catch (Exception)
        {
            // A concurrent invoice creation may have reserved for this invoice first;
            // the unique index on InvoiceId is the arbiter. Re-read it.
            await using var db2 = await dbFactory.CreateDbContextAsync(ct);
            var raced = await db2.Addresses.AsNoTracking()
                .FirstOrDefaultAsync(a => a.InvoiceId == invoiceId, ct);
            if (raced is not null)
            {
                return raced.Address;
            }
            throw;
        }
    }

    public async Task<int> FreeCountAsync(CancellationToken ct = default)
    {
        await using var db = await dbFactory.CreateDbContextAsync(ct);
        return await db.Addresses.CountAsync(a => a.InvoiceId == null, ct);
    }

    public async Task AddAsync(string address, CancellationToken ct = default)
    {
        await using var db = await dbFactory.CreateDbContextAsync(ct);
        if (await db.Addresses.AnyAsync(a => a.Address == address, ct))
        {
            return;
        }
        db.Addresses.Add(new TriAddress
        {
            Address = address,
            CreatedAt = DateTimeOffset.UtcNow
        });
        await db.SaveChangesAsync(ct);
    }

    public async Task<int> CountAllAsync(CancellationToken ct = default)
    {
        await using var db = await dbFactory.CreateDbContextAsync(ct);
        return await db.Addresses.CountAsync(ct);
    }
}
