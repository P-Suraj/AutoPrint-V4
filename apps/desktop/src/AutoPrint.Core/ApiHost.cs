namespace AutoPrint.Core;

/// <summary>Where the AutoPrint server lives. On 16 Nov 2026 a move to a second Vercel account
/// (auto-print-v4.vercel.app) was started and on 3 Dec 2026 the founder reversed it: the site stays on the original
/// account. A PC that saved the second address in its settings or connection file is moved back when they are read,
/// so the shop does not have to pair again.</summary>
public static class ApiHost
{
    public const string Current = "https://autoprint-v4.vercel.app";

    private static readonly string[] Retired = ["https://auto-print-v4.vercel.app"];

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
