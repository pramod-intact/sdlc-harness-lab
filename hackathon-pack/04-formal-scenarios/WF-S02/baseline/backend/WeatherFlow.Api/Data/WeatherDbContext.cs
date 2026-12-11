using Microsoft.EntityFrameworkCore;
using WeatherFlow.Api.Models;

namespace WeatherFlow.Api.Data;

public sealed class WeatherDbContext(DbContextOptions<WeatherDbContext> options) : DbContext(options)
{
    public DbSet<WeatherCacheEntry> WeatherCacheEntries => Set<WeatherCacheEntry>();

    protected override void OnModelCreating(ModelBuilder modelBuilder)
    {
        modelBuilder.Entity<WeatherCacheEntry>(entity =>
        {
            entity.ToTable("WeatherCacheEntries");
            entity.HasKey(e => e.LocationKey);
            entity.Property(e => e.LocationKey).HasMaxLength(64).IsRequired();
            entity.HasIndex(e => e.RetrievedAtUtcTicks);
        });
    }
}
