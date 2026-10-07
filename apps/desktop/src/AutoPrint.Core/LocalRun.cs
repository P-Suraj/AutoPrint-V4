using System.Security.Cryptography;
using System.Text;

namespace AutoPrint.Core;

/// <summary>
/// A second copy of the app for trying a build, beside the installed one and without touching it. It is asked for with
/// two environment variables and nothing else (no setting, no command the shopkeeper could meet by accident):
///   AUTOPRINT_DATA_DIR  a folder of its own for settings, the connection to the shop, the print record and the log
///   AUTOPRINT_API_URL   the server it talks to, for example http://127.0.0.1:8000 (optional)
/// The server address is honoured only together with a data folder, so the installed copy's own data, which is
/// connected to the real server, can never be pointed somewhere else. The folder may not be the installed copy's
/// folder, nor anything under it, nor the older AutoPrint's.
/// </summary>
/// <param name="DataDir">Full path of the separate data folder.</param>
/// <param name="ApiBaseUrl">The server to use, or null for the usual one.</param>
/// <param name="InstanceName">The "one copy per Windows user" name of this copy: different from the installed app's and
/// different for each folder, so both can run at the same time.</param>
public sealed record LocalRun(string DataDir, string? ApiBaseUrl, string InstanceName)
{
    public const string DataDirVariable = "AUTOPRINT_DATA_DIR", ApiUrlVariable = "AUTOPRINT_API_URL";

    public static LocalRun? FromEnvironment(string realInstanceName) => Parse(
        Environment.GetEnvironmentVariable(DataDirVariable), Environment.GetEnvironmentVariable(ApiUrlVariable),
        Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), realInstanceName, out _);

    /// <summary>Null means "run as the installed app always has". <paramref name="refused"/> then says why a value
    /// that was given was not used (for the log), or is null when nothing was asked for.</summary>
    public static LocalRun? Parse(string? dataDir, string? apiUrl, string localAppData, string realInstanceName, out string? refused)
    {
        refused = null;
        if (string.IsNullOrWhiteSpace(dataDir))
        {
            if (!string.IsNullOrWhiteSpace(apiUrl)) refused = ApiUrlVariable + " needs " + DataDirVariable + " as well";
            return null;
        }
        string full;
        try
        {
            if (!Path.IsPathFullyQualified(dataDir.Trim())) { refused = DataDirVariable + " must be a full path"; return null; }
            full = Path.TrimEndingDirectorySeparator(Path.GetFullPath(dataDir.Trim()));
        }
        catch (Exception e) when (e is ArgumentException or NotSupportedException or PathTooLongException) { refused = DataDirVariable + " is not a usable path"; return null; }

        // never the installed copy's data (AutoPrintV4), never the older AutoPrint's (AutoPrint), never a folder inside either
        foreach (var taken in new[] { "AutoPrintV4", "AutoPrint" })
        {
            var root = Path.TrimEndingDirectorySeparator(Path.GetFullPath(Path.Combine(localAppData, taken)));
            if (full.Equals(root, StringComparison.OrdinalIgnoreCase) || full.StartsWith(root + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase))
            { refused = DataDirVariable + " may not be a folder an installed AutoPrint uses"; return null; }
        }

        string? url = null;
        if (!string.IsNullOrWhiteSpace(apiUrl))
        {
            if (!Uri.TryCreate(apiUrl.Trim(), UriKind.Absolute, out var u) || (u.Scheme != Uri.UriSchemeHttp && u.Scheme != Uri.UriSchemeHttps))
            { refused = ApiUrlVariable + " must be an http or https address"; return null; }      // a wrong address must not quietly fall back to the real server
            url = apiUrl.Trim().TrimEnd('/');
        }
        var tag = Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(full.ToUpperInvariant())))[..12];
        return new LocalRun(full, url, realInstanceName + ".Local." + tag);
    }

    /// <summary>A connection saved in this folder for another server is not used with this one: the app shows a new
    /// code instead, and the saved one is left as it is until a new connection replaces it.</summary>
    public bool Fits(DeviceCredentials saved) =>
        ApiBaseUrl is null || string.Equals(saved.ApiBaseUrl.TrimEnd('/'), ApiBaseUrl, StringComparison.OrdinalIgnoreCase);
}

/// <summary>The credential store of a separate copy: the same encrypted file, in its own folder, and never a
/// connection that belongs to a different server than the one this copy was started for.</summary>
public sealed class LocalRunCredentialStore(ICredentialStore inner, LocalRun run) : ICredentialStore
{
    public DeviceCredentials? Load() => inner.Load() is { } saved && run.Fits(saved) ? saved : null;
    public void Save(DeviceCredentials credentials) => inner.Save(credentials);
    public void Clear() => inner.Clear();
}
