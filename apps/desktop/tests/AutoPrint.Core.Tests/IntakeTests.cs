using System.Text.Json;
using AutoPrint.Core.Shop;
using Xunit;

namespace AutoPrint.Core.Tests;

/// <summary>Requests that arrive from WhatsApp or another app (docs/INTAKE_DESIGN.md): the poll carries where they came
/// from, who sent them and the customer's caption, and the card shows those as plain words.</summary>
public class IntakeTests
{
    // JSON written with ' for " so it reads plainly here
    private const string Base = "'job_id':'7a6d5f8e-1111-4222-8333-444455556666','order_short_code':'A91F','document_name':'cv.pdf','page_count':3,'copies':1,'color':false,'duplex':false,'page_range':null,'amount_paise':300,'status':'awaiting_approval','created_at':'2026-12-03T12:00:00+00:00','approval_expires_at':'2026-12-03T13:00:00+00:00','attempt_count':0";

    private static JobSummary Parse(string extra) =>
        Assert.Single(JsonSerializer.Deserialize<JobListResponse>(
            ("{'shop_code':'TST001','shop_name':'Shop','contract_version':1,'jobs':[{" + Base + extra + "}]}").Replace('\'', '"'), Wire.Json)!.Jobs);

    private static JobSummary Job(string? source, string? sender = null, string? note = null) =>
        FakeShopApi.Job(JobStatus.AwaitingApproval) with { Source = source, SenderLabel = sender, Note = note };

    [Fact]
    public void A_poll_from_an_older_server_without_the_fields_is_a_website_request()
    {
        var j = Parse("");
        Assert.Equal(((string?)null, (string?)null, (string?)null), (j.Source, j.SenderLabel, j.Note));
        Assert.Null(JobText.Source(j)); Assert.Null(JobText.Sender(j)); Assert.Null(JobText.Note(j));
    }

    [Fact]
    public void A_poll_with_the_fields_maps_them_by_their_snake_case_names()
    {
        var j = Parse(",'source':'whatsapp','sender_label':'Ravi ··4821','note':'2 copies please'");
        Assert.Equal(("whatsapp", "Ravi ··4821", "2 copies please"), (j.Source, j.SenderLabel, j.Note));
        var nulls = Parse(",'source':'web','sender_label':null,'note':null");
        Assert.Equal(("web", (string?)null, (string?)null), (nulls.Source, nulls.SenderLabel, nulls.Note));
    }

    [Fact]
    public void A_source_this_app_does_not_know_yet_does_not_break_the_poll()
    {
        var j = Parse(",'source':'email','sender_label':'a@b','note':null");
        Assert.Equal("Other app", JobText.Source(j));
    }

    [Fact]
    public void Website_requests_show_nothing_new()
    {
        foreach (var source in new[] { null, "", "web", "WEB " })
        {
            var j = Job(source, sender: "Someone");
            Assert.Null(JobText.Source(j));
            Assert.Null(JobText.Sender(j));            // a sender is only shown beside a source
            Assert.Null(JobText.Note(j));
        }
    }

    [Fact]
    public void WhatsApp_and_other_app_requests_say_where_they_came_from_and_who_sent_them()
    {
        var wa = Job("whatsapp", "Ravi ··4821", "Please staple");
        Assert.Equal(("WhatsApp", "Ravi ··4821", "Customer wrote: “Please staple”"), (JobText.Source(wa), JobText.Sender(wa), JobText.Note(wa)));
        var other = Job("intake", null, null);
        Assert.Equal(("Other app", (string?)null, (string?)null), (JobText.Source(other), JobText.Sender(other), JobText.Note(other)));
        Assert.Null(JobText.Note(Job("whatsapp", "Ravi", "   \n\t ")));
    }

    [Fact]
    public void A_multi_line_or_tricky_note_becomes_one_plain_line()
    {
        var n = JobText.Note(Job("whatsapp", note: "  line one\r\n\r\nline\ttwo\u0000‮gnp.exe​  "))!;
        Assert.Equal("Customer wrote: “line one line two gnp.exe”", n);
        Assert.DoesNotContain('\n', n); Assert.DoesNotContain('‮', n);
        Assert.Equal("Ravi ··4821", JobText.Sender(Job("intake", "Ravi\n··4821")));
    }

    [Fact]
    public void A_long_note_is_cut_to_200_characters_without_splitting_an_emoji()
    {
        var n = JobText.Flatten(new string('a', 199) + "👍👍👍", 200)!;
        Assert.Equal(new string('a', 199) + "…", n);
        var e = JobText.Flatten(new string('a', 198) + "👍👍👍", 200)!;
        Assert.Equal(new string('a', 198) + "👍…", e);
        Assert.Equal(200, new System.Globalization.StringInfo(e).LengthInTextElements);
        Assert.Equal("👨‍👩‍👧", JobText.Flatten("👨‍👩‍👧", 200));      // the joiner inside a family emoji is kept
        Assert.Equal(60, JobText.Sender(Job("whatsapp", new string('x', 500)))!.Length);
    }
}
