using BTCPayServer.Abstractions.Contracts;
using Microsoft.EntityFrameworkCore;

namespace BTCPayServer.Plugins.Triangles.Data;

[PluginDatabase("Triangles_Migrations")]
public class TriDbContext(DbContextOptions<TriDbContext> options) : BasePluginDbContext<TriDbContext>(options)
{
    public TriDbContext() : this(new DbContextOptions<TriDbContext>())
    {
    }

    public DbSet<TriAddress> Addresses { get; set; }

    protected override void OnModelCreating(ModelBuilder modelBuilder)
    {
        base.OnModelCreating(modelBuilder);
        modelBuilder.HasDefaultSchema("TrianglesPlugin");
        modelBuilder.Entity<TriAddress>(b =>
        {
            b.ToTable("Addresses");
            b.HasKey(x => x.Id);
            b.Property(x => x.Address).HasMaxLength(64).IsRequired();
            b.Property(x => x.InvoiceId).HasMaxLength(100);
            b.Property(x => x.StoreId).HasMaxLength(100);
            b.HasIndex(x => x.Address).IsUnique();
            b.HasIndex(x => x.InvoiceId).IsUnique();
            b.HasIndex(x => x.StoreId);
        });
    }
}

public class TriAddress
{
    public long Id { get; set; }
    public string? StoreId { get; set; }
    public string Address { get; set; } = string.Empty;
    public string? InvoiceId { get; set; }
    public DateTimeOffset? ReservedAt { get; set; }
    public DateTimeOffset CreatedAt { get; set; }
}
