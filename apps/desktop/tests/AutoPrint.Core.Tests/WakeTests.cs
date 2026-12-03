using System.Text;
using AutoPrint.Core;
using AutoPrint.Core.Agent;
using AutoPrint.Core.Shop;
using Xunit;

namespace AutoPrint.Core.Tests;

internal sealed class FakeWake : IWakeSource
{
    public bool Connected { get; set; }
    public event Action? Woken;
    public event Action? Lost;
    public List<WakeChannel?> Used { get; } = [];
    public void Use(WakeChannel? channel) { lock (Used) Used.Add(channel); }
    public void Wake() => Woken?.Invoke();
    public void Lose() => Lost?.Invoke();
}

/// <summary>4.0.8: the agent checks in rarely while a wake channel listens, and at once when it is woken.</summary>
public class WakeChannelTests
{
    private static readonly WakeChannel Channel = new("wss://x.supabase.co/realtime/v1/websocket", "sb_publishable_k", "ap-wake-1");

    [Fact]
    public void Check_ins_are_5_minutes_apart_while_listening_and_1_minute_apart_otherwise()
    {
        using var rig = new Rig();
        var wake = new FakeWake();
        var agent = new AgentService(rig.Api, rig.Orchestrator, wake: wake);
        Assert.Equal(TimeSpan.FromMinutes(1), agent.NextDelay(0));
        wake.Connected = true;
        Assert.Equal(TimeSpan.FromMinutes(5), agent.NextDelay(0));
        Assert.True(agent.NextDelay(1) < TimeSpan.FromSeconds(3));            // a failure still retries quickly
        Assert.Equal(TimeSpan.FromMinutes(1), new AgentService(rig.Api, rig.Orchestrator).NextDelay(0));   // no wake source at all
    }

    [Fact]
    public async Task A_signal_polls_at_once_and_the_poll_says_where_to_listen()
    {
        using var rig = new Rig();
        rig.Api.NextClaim = null;
        rig.Api.OnPoll = _ => FakeShopApi.Queue() with { Wake = Channel };
        var wake = new FakeWake { Connected = true };
        // a very long wait between check-ins: only a signal can cause the second poll
        var agent = new AgentService(rig.Api, rig.Orchestrator, TimeSpan.FromHours(1), wake: wake, idleEvery: TimeSpan.FromHours(1));
        using var cts = new CancellationTokenSource();
        var run = agent.RunAsync(cts.Token);
        await Wait.Until(() => rig.Api.PollCount == 1 && agent.State.Online);
        lock (wake.Used) Assert.Equal(Channel, wake.Used[^1]);
        await Task.Delay(2100);                                                // the 2 s limit since the last poll has passed
        wake.Wake();
        await Wait.Until(() => rig.Api.PollCount == 2);
        wake.Wake(); wake.Wake(); wake.Wake();                                 // a burst right after: no new poll yet
        await Task.Delay(300);
        Assert.Equal(2, rig.Api.PollCount);
        cts.Cancel(); await run;
        lock (wake.Used) Assert.Null(wake.Used[^1]);                           // stopping the agent stops listening
    }

    [Theory]
    [InlineData("https://autoprint-v4.vercel.app", ApiHost.Current)]
    [InlineData("https://AUTO-PRINT-V4.vercel.app/", ApiHost.Current)]
    [InlineData("https://auto-print-v4.vercel.app", ApiHost.Current)]
    [InlineData("http://127.0.0.1:8000", "http://127.0.0.1:8000")]
    public void A_saved_second_account_address_moves_back_to_the_original(string saved, string used) => Assert.Equal(used, ApiHost.Migrate(saved));

    [Fact]
    public void A_connection_saved_with_the_second_address_loads_with_the_original()
    {
        var dir = Path.Combine(Path.GetTempPath(), "ap-cred-" + Guid.NewGuid().ToString("N"));
        try
        {
            var store = new DpapiCredentialStore(Path.Combine(dir, "device.bin"));
            store.Save(new DeviceCredentials(Guid.NewGuid(), "secret", "TST001", "Test", "https://auto-print-v4.vercel.app"));
            Assert.Equal(ApiHost.Current, store.Load()!.ApiBaseUrl);
        }
        finally { try { Directory.Delete(dir, true); } catch (IOException) { } }
    }

    private const string Topic = "realtime:ap-wake-1";
    private static byte[] B(string s) => Encoding.UTF8.GetBytes(s);

    [Fact]
    public void Channel_messages_are_understood_and_anything_else_is_ignored()
    {
        Assert.Equal(RealtimeWake.Frame.Joined, RealtimeWake.Classify(B("{\"topic\":\"realtime:ap-wake-1\",\"event\":\"phx_reply\",\"ref\":\"1\",\"payload\":{\"status\":\"ok\",\"response\":{}}}"), Topic));
        Assert.Equal(RealtimeWake.Frame.Refused, RealtimeWake.Classify(B("{\"topic\":\"realtime:ap-wake-1\",\"event\":\"phx_reply\",\"ref\":\"1\",\"payload\":{\"status\":\"error\"}}"), Topic));
        Assert.Equal(RealtimeWake.Frame.Other, RealtimeWake.Classify(B("{\"topic\":\"phoenix\",\"event\":\"phx_reply\",\"ref\":\"2\",\"payload\":{\"status\":\"ok\"}}"), Topic));   // heartbeat reply
        Assert.Equal(RealtimeWake.Frame.Wake, RealtimeWake.Classify(B("{\"topic\":\"realtime:ap-wake-1\",\"event\":\"broadcast\",\"ref\":null,\"payload\":{\"type\":\"broadcast\",\"event\":\"wake\",\"payload\":{}}}"), Topic));
        Assert.Equal(RealtimeWake.Frame.Other, RealtimeWake.Classify(B("{\"topic\":\"realtime:other\",\"event\":\"broadcast\",\"payload\":{\"event\":\"wake\"}}"), Topic));
        Assert.Equal(RealtimeWake.Frame.Closed, RealtimeWake.Classify(B("{\"topic\":\"realtime:ap-wake-1\",\"event\":\"phx_close\",\"payload\":{}}"), Topic));
        Assert.Equal(RealtimeWake.Frame.Other, RealtimeWake.Classify(B("not json"), Topic));
        Assert.Equal(RealtimeWake.Frame.Other, RealtimeWake.Classify(B("[1,2]"), Topic));
    }
}
