using System.Net.Http;
using System.Text.Json;

namespace AutoPrint.Core;

/// <summary>Tells the shopkeeper when a newer AutoPrint has been released, so shops do not stay on an old version
/// (an old version can poll the server far more often than today's, which is what paused the free Vercel plan in
/// November 2026). It asks GitHub, not the AutoPrint server, so it costs the server nothing: once shortly after start,
/// then every 12 hours. It only shows a message and a download link; it never downloads or installs anything by
/// itself, so nothing changes in the middle of the shop's work.</summary>
public static class UpdateCheck
{
    public const string LatestReleaseApi = "https://api.github.com/repos/P-Suraj/AutoPrint-V4/releases/latest";
    /// <summary>The same link as the website's download buttons: always the newest installer.</summary>
    public const string DownloadUrl = "https://github.com/P-Suraj/AutoPrint-V4/releases/latest/download/AutoPrintSetup.exe";
    public static readonly TimeSpan FirstAfter = TimeSpan.FromMinutes(2), Every = TimeSpan.FromHours(12);

    /// <summary>"v4.1.0" or "4.1.0" as a version; null for anything else (a pre-release tag, an empty answer).</summary>
    public static Version? Parse(string? tag)
    {
        var t = (tag ?? "").Trim();
        if (t.StartsWith('v') || t.StartsWith('V')) t = t[1..];
        return t.Split('.').Length == 3 && Version.TryParse(t, out var v) ? v : null;
    }

    /// <summary>The released version when it is newer than the running one, else null.</summary>
    public static string? NewerThan(string running, string? latestTag)
    {
        var have = Parse(running);
        var latest = Parse(latestTag);
        return have is not null && latest is not null && latest > have ? latest.ToString(3) : null;
    }

    /// <summary>The tag of GitHub's "latest" release (drafts and pre-releases are never "latest"), or null when GitHub
    /// cannot be reached or answers anything unexpected. Never throws: a failed check just waits for the next one.</summary>
    public static async Task<string?> LatestTagAsync(HttpClient http, CancellationToken ct)
    {
        try
        {
            using var req = new HttpRequestMessage(HttpMethod.Get, LatestReleaseApi);
            req.Headers.UserAgent.ParseAdd("AutoPrint-ShopApp");          // GitHub refuses requests without one
            req.Headers.Accept.ParseAdd("application/vnd.github+json");
            using var cts = CancellationTokenSource.CreateLinkedTokenSource(ct);
            cts.CancelAfter(TimeSpan.FromSeconds(20));
            using var res = await http.SendAsync(req, cts.Token).ConfigureAwait(false);
            if (!res.IsSuccessStatusCode) return null;
            await using var body = await res.Content.ReadAsStreamAsync(cts.Token).ConfigureAwait(false);
            using var doc = await JsonDocument.ParseAsync(body, cancellationToken: cts.Token).ConfigureAwait(false);
            return doc.RootElement.TryGetProperty("tag_name", out var tag) && tag.ValueKind == JsonValueKind.String ? tag.GetString() : null;
        }
        catch (Exception) when (!ct.IsCancellationRequested)
        {
            return null;
        }
    }
}
