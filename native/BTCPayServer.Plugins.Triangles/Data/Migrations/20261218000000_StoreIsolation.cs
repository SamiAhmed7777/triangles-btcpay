using Microsoft.EntityFrameworkCore.Infrastructure;
using Microsoft.EntityFrameworkCore.Migrations;

#nullable disable

namespace BTCPayServer.Plugins.Triangles.Data.Migrations;

[DbContext(typeof(TriDbContext))]
[Migration("20261218000000_StoreIsolation")]
public class StoreIsolation : Migration
{
    protected override void Up(MigrationBuilder migrationBuilder)
    {
        // Pre-existing rows (created before store isolation) keep StoreId = NULL and
        // are never reserved by the "StoreId = @store" filter; they can be deleted.
        migrationBuilder.AddColumn<string>(
            name: "StoreId",
            schema: "TrianglesPlugin",
            table: "Addresses",
            type: "character varying(100)",
            maxLength: 100,
            nullable: true);

        migrationBuilder.CreateIndex(
            name: "IX_Addresses_StoreId",
            schema: "TrianglesPlugin",
            table: "Addresses",
            column: "StoreId");
    }

    protected override void Down(MigrationBuilder migrationBuilder)
    {
        migrationBuilder.DropIndex(
            name: "IX_Addresses_StoreId",
            schema: "TrianglesPlugin",
            table: "Addresses");

        migrationBuilder.DropColumn(
            name: "StoreId",
            schema: "TrianglesPlugin",
            table: "Addresses");
    }
}
