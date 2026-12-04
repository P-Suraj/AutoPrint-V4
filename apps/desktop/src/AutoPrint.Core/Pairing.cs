using System.Net.Http.Json;
using System.Security.Cryptography;
using AutoPrint.Core.Shop;

namespace AutoPrint.Core;

public sealed record PairStartRequest(string DisplayName, string PollToken, string DeviceSecret);
public sealed record PairStartResponse(string PairCode, DateTimeOffset ExpiresAt);
public sealed record PairPollRequest(string PollToken);
public sealed record PairPollResponse(string Status, Guid? DeviceId, string? ShopCode, string? ShopName);

public sealed record PairingSession(string Code, string PollToken, string DeviceSecret, DateTimeOffset ExpiresAt, string ApiBaseUrl);

/// <summary>
/// Device-initiated pairing. The app makes its own secret, shows a short code, and waits for the founder to approve
/// that code for a shop. No secret ever comes back from the server.
/// </summary>
public static class Pairing
{
    private static string Random32() => Convert.ToHexString(RandomNumberGenerator.GetBytes(32)).ToLowerInvariant();

    public static async Task<PairingSession> StartAsync(HttpClient http, string baseUrl, string displayName, CancellationToken ct)
    {
        var poll = Random32();
        var secret = Random32();
        var res = await PostAsync<PairStartRequest, PairStartResponse>(http, baseUrl, "/v1/agent/pair/start", new(displayName, poll, secret), ct);
        return new PairingSession(res.PairCode, poll, secret, res.ExpiresAt, baseUrl);
    }

    public static Task<PairPollResponse> PollOnceAsync(HttpClient http, PairingSession s, CancellationToken ct) =>
        PostAsync<PairPollRequest, PairPollResponse>(http, s.ApiBaseUrl, "/v1/agent/pair/poll", new(s.PollToken), ct);

    /// <summary>How long to wait before the next poll, given how long this code has been shown. Quick while someone is
    /// likely approving it right now; slow after that, so a PC left on the pairing screen (or in the tray) costs little.
    /// Approving later still connects within 20 s.</summary>
    public static TimeSpan PollDelay(TimeSpan shownFor) =>
        shownFor < TimeSpan.FromMinutes(2) ? TimeSpan.FromSeconds(3) : TimeSpan.FromSeconds(20);

    /// <summary>Polls until the founder approves, the code expires, or the user cancels: every 3 s for the first two
    /// minutes, then every 20 s (<see cref="PollDelay"/>). <paramref name="every"/> fixes the interval (tests).</summary>
    public static async Task<DeviceCredentials?> WaitForApprovalAsync(
        HttpClient http, PairingSession s, TimeSpan? every, CancellationToken ct, Action<bool>? reachable = null)
    {
        var shown = System.Diagnostics.Stopwatch.StartNew();
        while (!ct.IsCancellationRequested)
        {
            try
            {
                var r = await PollOnceAsync(http, s, ct);
                reachable?.Invoke(true);
                if (r.Status == "approved" && r.DeviceId is { } id && !string.IsNullOrEmpty(r.ShopCode))
                    return new DeviceCredentials(id, s.DeviceSecret, r.ShopCode, r.ShopName ?? r.ShopCode, s.ApiBaseUrl);
                if (r.Status == "expired") return null;
            }
            catch (ServerUnreachableException) { reachable?.Invoke(false); /* offline: keep waiting; the code stays valid for 15 minutes */ }
            await Task.Delay(every ?? PollDelay(shown.Elapsed), ct);
        }
        return null;
    }

    private static async Task<TRes> PostAsync<TReq, TRes>(HttpClient http, string baseUrl, string path, TReq body, CancellationToken ct)
    {
        try
        {
            using var res = await http.PostAsJsonAsync(baseUrl.TrimEnd('/') + path, body, Wire.Json, ct);
            if (res.IsSuccessStatusCode)
                return await res.Content.ReadFromJsonAsync<TRes>(Wire.Json, ct) ?? throw new ServerUnreachableException("The server sent an empty reply.");
            if ((int)res.StatusCode >= 500) throw new ServerUnreachableException($"The server had a problem (HTTP {(int)res.StatusCode}).");
            throw new ApiRejectedException("unknown", "The request was refused.", res.StatusCode);
        }
        catch (OperationCanceledException) when (ct.IsCancellationRequested) { throw; }
        // a timeout arrives as a cancellation nobody asked for; a Wi-Fi sign-in page arrives as a reply that is not JSON
        catch (Exception e) when (e is HttpRequestException or OperationCanceledException or IOException or System.Text.Json.JsonException or NotSupportedException)
        { throw new ServerUnreachableException("Could not reach AutoPrint.", e); }
    }
}
