namespace AutoPrint.Core;

/// <summary>Where the AutoPrint server lives. On 16 Nov 2026 it moved to a new Vercel account and a new address,
/// because the old account was paused for using up its free allowance. A PC paired before the move saved the old
/// address in its settings and its connection file; both are moved to the new one when they are read, so the shop
/// does not have to pair again.</summary>
public static class ApiHost
{
    public const string Current = "https://auto-print-v4.vercel.app";

    private static readonly string[] Retired = ["https://autoprint-v4.vercel.app"];

    /// <summary>The address to use for a saved one: the current address for a retired one, otherwise unchanged
    /// (a test server or a local demo is left alone).</summary>
    public static string Migrate(string url)
    {
        var trimmed = url.Trim().TrimEnd('/');
        foreach (var old in Retired)
            if (string.Equals(trimmed, old, StringComparison.OrdinalIgnoreCase)) return Current;
        return url;
    }
}
