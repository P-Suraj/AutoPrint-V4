using System.Net.WebSockets;
using System.Text;
using System.Text.Json;
using AutoPrint.Core.Shop;

namespace AutoPrint.Core.Agent;

/// <summary>Something that tells the agent "poll now". Lets the agent check in rarely while nothing happens.</summary>
public interface IWakeSource
{
    /// <summary>True while signals can arrive. Only then may the agent wait long between check-ins.</summary>
    bool Connected { get; }
    /// <summary>A signal arrived: something changed for this shop.</summary>
    event Action? Woken;
    /// <summary>The connection was lost (often the network): worth checking at once whether the server is reachable.</summary>
    event Action? Lost;
    /// <summary>Listen where the server said (from each poll), or stop listening with null. Same value: nothing happens.</summary>
    void Use(WakeChannel? channel);
}

/// <summary>
/// Listens on the shop's Supabase Realtime channel (server side: apps/api/app/wake.py). One websocket, kept open,
/// reconnecting with growing pauses (2 s up to 5 min) when it drops. The connection goes to Supabase, not to the
/// AutoPrint server, so listening costs the free Vercel allowance nothing. The signal carries no data: it only makes
/// the agent poll sooner, and the agent limits how often that can happen. Nothing here can stop printing: when it
/// cannot connect, the agent simply checks in every minute as it would without it.
/// Protocol: Phoenix channels v1 (JSON objects), as Supabase's own clients speak it.
/// </summary>
public sealed class RealtimeWake : IWakeSource, IDisposable
{
    private static readonly TimeSpan Heartbeat = TimeSpan.FromSeconds(25);
    private static readonly TimeSpan ConnectTimeout = TimeSpan.FromSeconds(15);

    private readonly Action<string>? _log;
    private readonly object _gate = new();
    private readonly Random _rng = new();
    private WakeChannel? _channel;
    private CancellationTokenSource? _run;
    private int _connected;

    public RealtimeWake(Action<string>? log = null) { _log = log; }

    public event Action? Woken;
    public event Action? Lost;
    public bool Connected => Volatile.Read(ref _connected) == 1;

    public void Use(WakeChannel? channel)
    {
        lock (_gate)
        {
            if (channel == _channel) return;
            _channel = channel;
            _run?.Cancel(); _run?.Dispose(); _run = null;
            Interlocked.Exchange(ref _connected, 0);
            if (channel is null || !channel.Url.StartsWith("wss://", StringComparison.OrdinalIgnoreCase)) return;
            var cts = new CancellationTokenSource();
            _run = cts;
            _ = Task.Run(() => LoopAsync(channel, cts.Token));
        }
    }

    public void Dispose() => Use(null);

    private void Log(string m) { try { _log?.Invoke(m); } catch (Exception) { /* logging must never stop listening */ } }
    private static void Raise(Action? a) { try { a?.Invoke(); } catch (Exception) { /* a listener's fault is not ours */ } }

    private async Task LoopAsync(WakeChannel channel, CancellationToken ct)
    {
        int failures = 0;
        while (!ct.IsCancellationRequested)
        {
            bool joined = false;
            try { joined = await SessionAsync(channel, () => { failures = 0; joined = true; }, ct); }
            catch (OperationCanceledException) when (ct.IsCancellationRequested) { break; }
            catch (Exception e) { if (failures == 0) Log("wake channel: " + SafeText.Describe(e)); }
            if (Interlocked.Exchange(ref _connected, 0) == 1 && !ct.IsCancellationRequested) Raise(Lost);
            if (!joined) failures++;
            var secs = Math.Min(300, 2 * Math.Pow(2, Math.Min(Math.Max(failures, 1) - 1, 8)));
            try { await Task.Delay(TimeSpan.FromSeconds(secs * (0.85 + _rng.NextDouble() * 0.3)), ct); }
            catch (OperationCanceledException) { break; }
        }
    }

    /// <returns>Whether the channel was joined before the connection ended.</returns>
    private async Task<bool> SessionAsync(WakeChannel channel, Action onJoined, CancellationToken ct)
    {
        using var ws = new ClientWebSocket();
        ws.Options.KeepAliveInterval = TimeSpan.FromSeconds(20);
        var uri = new Uri(channel.Url + "?apikey=" + Uri.EscapeDataString(channel.Key) + "&vsn=1.0.0");
        using (var connect = CancellationTokenSource.CreateLinkedTokenSource(ct))
        {
            connect.CancelAfter(ConnectTimeout);
            await ws.ConnectAsync(uri, connect.Token);
        }
        string topic = "realtime:" + channel.Topic;
        var send = new SemaphoreSlim(1, 1);
        int nextRef = 1;
        async Task SendAsync(object msg)
        {
            var bytes = JsonSerializer.SerializeToUtf8Bytes(msg);
            await send.WaitAsync(ct);
            try { await ws.SendAsync(bytes, WebSocketMessageType.Text, true, ct); }
            finally { send.Release(); }
        }

        await SendAsync(new Dictionary<string, object?>
        {
            ["topic"] = topic, ["event"] = "phx_join", ["ref"] = "1", ["join_ref"] = "1",
            ["payload"] = new Dictionary<string, object?>
            {
                ["config"] = new Dictionary<string, object?>
                {
                    ["broadcast"] = new Dictionary<string, object?> { ["self"] = false, ["ack"] = false },
                    ["presence"] = new Dictionary<string, object?> { ["key"] = "" },
                    ["private"] = false,
                },
            },
        });

        using var stop = CancellationTokenSource.CreateLinkedTokenSource(ct);
        var beats = Task.Run(async () =>
        {
            while (!stop.IsCancellationRequested)
            {
                await Task.Delay(Heartbeat, stop.Token);
                await SendAsync(new Dictionary<string, object?>
                { ["topic"] = "phoenix", ["event"] = "heartbeat", ["payload"] = new Dictionary<string, object?>(), ["ref"] = (++nextRef).ToString() });
            }
        }, stop.Token);

        bool joined = false;
        var buffer = new byte[8192];
        using var message = new MemoryStream();
        try
        {
            while (ws.State == WebSocketState.Open)
            {
                if (beats.IsFaulted) await beats;                       // a failed heartbeat means the connection is gone
                message.SetLength(0);
                WebSocketReceiveResult r;
                do
                {
                    r = await ws.ReceiveAsync(buffer, ct);
                    if (r.MessageType == WebSocketMessageType.Close) return joined;
                    message.Write(buffer, 0, r.Count);
                    if (message.Length > 1 << 20) throw new InvalidDataException("wake channel message too large");
                } while (!r.EndOfMessage);

                switch (Classify(message.ToArray(), topic))
                {
                    case Frame.Joined:
                        joined = true; onJoined();
                        Interlocked.Exchange(ref _connected, 1);
                        Log("wake channel: listening");
                        break;
                    case Frame.Refused: throw new InvalidOperationException("the wake channel refused to join");
                    case Frame.Closed: return joined;
                    case Frame.Wake: Raise(Woken); break;
                }
            }
            return joined;
        }
        finally
        {
            stop.Cancel();
            try { await beats; } catch (Exception) { /* stopped */ }
            if (ws.State == WebSocketState.Open)
                try { await ws.CloseOutputAsync(WebSocketCloseStatus.NormalClosure, null, CancellationToken.None); } catch (Exception) { /* closing anyway */ }
        }
    }

    internal enum Frame { Other, Joined, Refused, Closed, Wake }

    /// <summary>What one message from the channel means. Anything not understood is ignored.</summary>
    internal static Frame Classify(byte[] utf8, string topic)
    {
        try
        {
            using var doc = JsonDocument.Parse(utf8);
            var root = doc.RootElement;
            string? Str(JsonElement e, string name) => e.ValueKind == JsonValueKind.Object && e.TryGetProperty(name, out var v) && v.ValueKind == JsonValueKind.String ? v.GetString() : null;
            if (Str(root, "topic") != topic) return Frame.Other;
            var ev = Str(root, "event");
            root.TryGetProperty("payload", out var payload);
            switch (ev)
            {
                case "phx_reply" when Str(root, "ref") == "1":
                    return Str(payload, "status") == "ok" ? Frame.Joined : Frame.Refused;
                case "phx_close":
                case "phx_error":
                    return Frame.Closed;
                case "broadcast":
                    return Str(payload, "event") == "wake" ? Frame.Wake : Frame.Other;
                default:
                    return Frame.Other;
            }
        }
        catch (JsonException) { return Frame.Other; }
    }
}
