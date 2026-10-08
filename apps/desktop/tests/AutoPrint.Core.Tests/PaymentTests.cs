using System.Net;
using System.Text;
using System.Text.Json;
using AutoPrint.Core;
using AutoPrint.Core.Agent;
using AutoPrint.Core.Printing;
using AutoPrint.Core.Shop;

namespace AutoPrint.Core.Tests;

/// <summary>Online payment as the shop app sees it: two optional fields on each request, one job state it must never
/// show, and words about money that have to be exactly right.</summary>
public class PaymentWireTests
{
    private const string Head = """{"shop_code":"TST001","shop_name":"Shop","contract_version":1,"jobs":[""";
    private static string Job(string status, string more = "") =>
        $$"""{"job_id":"{{Guid.NewGuid()}}","order_short_code":"A91F","document_name":"cv.pdf","page_count":3,"copies":2,"color":false,"duplex":true,"page_range":null,"amount_paise":720,"status":"{{status}}","created_at":"2026-10-05T12:00:00+00:00","approval_expires_at":null,"attempt_count":0{{more}}}""";

    private static JobSummary One(string status, string more = "") =>
        Assert.Single(JsonSerializer.Deserialize<JobListResponse>(Head + Job(status, more) + "]}", Wire.Json)!.Jobs);

    [Fact]
    public void A_request_without_the_payment_fields_is_collected_at_the_counter_as_before()
    {
        var j = One("awaiting_approval");
        Assert.Equal(((PaymentStatus?)null, (RefundStatus?)null), (j.PaymentStatus, j.RefundStatus));
        Assert.False(JobText.IsPaid(j));
        Assert.Equal(("TO COLLECT", (string?)null, (string?)null, (string?)null), (JobText.PayLabel(j), JobText.PaidNote(j), JobText.RefundWarning(j), JobText.RefundNote(j)));
    }

    [Fact]
    public void Null_and_not_required_mean_the_same_as_absent()
    {
        foreach (var j in new[] { One("awaiting_approval", ""","payment_status":null,"refund_status":null"""), One("awaiting_approval", ""","payment_status":"not_required","refund_status":null""") })
        {
            Assert.False(JobText.IsPaid(j));
            Assert.Equal("TO COLLECT", JobText.PayLabel(j));
            Assert.Null(JobText.RefundWarning(j));
        }
    }

    [Theory]
    [InlineData("not_required", PaymentStatus.NotRequired)]
    [InlineData("pending", PaymentStatus.Pending)]
    [InlineData("paid", PaymentStatus.Paid)]
    [InlineData("failed", PaymentStatus.Failed)]
    [InlineData("refunded", PaymentStatus.Refunded)]
    public void Every_payment_status_of_the_contract_is_read(string wire, PaymentStatus expected) =>
        Assert.Equal(expected, One("awaiting_approval", $""","payment_status":"{wire}" """).PaymentStatus);

    [Theory]
    [InlineData("pending", RefundStatus.Pending, "Refund in progress")]
    [InlineData("refunded", RefundStatus.Refunded, "Refunded")]
    [InlineData("failed", RefundStatus.Failed, "Refund failed. Settle with the customer at the counter.")]
    public void Every_refund_status_is_read_and_said_in_plain_words(string wire, RefundStatus expected, string words)
    {
        var j = One("rejected", $""","payment_status":"paid","refund_status":"{wire}" """);
        Assert.Equal(expected, j.RefundStatus);
        Assert.Equal(words, JobText.RefundNote(j));
    }

    [Fact]
    public void Only_paid_is_paid()
    {
        foreach (var status in Enum.GetValues<PaymentStatus>())
            Assert.Equal(status == PaymentStatus.Paid, JobText.IsPaid(FakeShopApi.Job(JobStatus.AwaitingApproval) with { PaymentStatus = status }));
        var paid = FakeShopApi.Job(JobStatus.AwaitingApproval) with { PaymentStatus = PaymentStatus.Paid };
        Assert.Equal(("PAID ONLINE", "Nothing to collect"), (JobText.PayLabel(paid), JobText.PaidNote(paid)));
    }

    [Fact]
    public void An_unpaid_request_is_read_without_an_error_and_has_words_of_its_own()
    {
        var j = One("awaiting_payment", ""","payment_status":"pending" """);
        Assert.Equal(JobStatus.AwaitingPayment, j.Status);
        Assert.False(JobText.IsActive(j.Status));                         // never counted as open work
        Assert.Equal("Waiting for payment", JobText.State(j.Status));
    }

    private sealed class Canned(string body) : HttpMessageHandler
    {
        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken ct) =>
            Task.FromResult(new HttpResponseMessage(HttpStatusCode.OK) { Content = new StringContent(body, Encoding.UTF8, "application/json") });
    }

    [Fact]
    public async Task An_unpaid_request_that_arrives_anyway_never_reaches_the_app()
    {
        var body = Head + Job("awaiting_payment", ""","payment_status":"pending" """) + "," + Job("awaiting_approval", ""","payment_status":"paid" """) + "," + Job("approved") + "]}";
        using var http = new HttpClient(new Canned(body));
        var api = new ShopApi(http, new DeviceCredentials(Guid.NewGuid(), "not-a-real-secret", "TST001", "Shop", "http://example.invalid"), "test");
        var snap = await api.PollAsync(default);
        Assert.Equal([JobStatus.AwaitingApproval, JobStatus.Approved], snap.Jobs.Select(j => j.Status));
        // and so it makes no sound either
        var policy = new AlertPolicy();
        policy.Next([], DateTimeOffset.UtcNow);
        Assert.Equal(1, policy.Next(snap.Jobs, DateTimeOffset.UtcNow).Count);
    }
}

public class PaymentWordsTests
{
    private static JobSummary Paid(int paise, JobStatus status = JobStatus.AwaitingApproval) =>
        FakeShopApi.Job(status) with { AmountPaise = paise, PaymentStatus = PaymentStatus.Paid, OrderFiles = 3, OrderTotalPaise = 7400 };

    [Fact]
    public void Rejecting_one_paid_file_says_that_files_amount()
    {
        Assert.Equal("This will refund ₹14 to the customer.", JobText.RefundWarning(Paid(1400)));
        Assert.Equal("This will refund ₹27.50 to the customer.", JobText.RefundWarning(Paid(2750)));
    }

    [Fact]
    public void Rejecting_a_whole_paid_order_says_the_sum_of_the_files_being_rejected()
    {
        JobSummary[] order = [Paid(1400), Paid(1000), Paid(5000)];
        Assert.Equal("This will refund ₹74 to the customer.", JobText.RefundWarning(order));
        // one file was answered already: only what is rejected now goes back
        Assert.Equal("This will refund ₹60 to the customer.", JobText.RefundWarning(order.Skip(1)));
    }

    [Fact]
    public void An_unpaid_request_is_rejected_without_any_warning()
    {
        var unpaid = FakeShopApi.Job(JobStatus.AwaitingApproval);
        Assert.Null(JobText.RefundWarning(unpaid));
        Assert.Null(JobText.RefundWarning([unpaid, unpaid with { PaymentStatus = PaymentStatus.NotRequired }]));
        Assert.Null(JobText.RefundWarning(Array.Empty<JobSummary>()));
    }

    [Fact]
    public void A_paid_request_that_did_not_go_through_can_be_printed_again_until_the_refund_starts()
    {
        var failed = Paid(600, JobStatus.Failed);
        Assert.True(JobText.CanPrintAgainBeforeRefund(failed));
        Assert.Contains("one hour", JobText.HeldForAnHour);
        Assert.False(JobText.CanPrintAgainBeforeRefund(failed with { RefundStatus = RefundStatus.Pending }));
        Assert.False(JobText.CanPrintAgainBeforeRefund(failed with { PaymentStatus = null }));              // unpaid: as before, no such line
        Assert.False(JobText.CanPrintAgainBeforeRefund(Paid(600, JobStatus.Rejected)));
    }

    [Fact]
    public void Needs_attention_on_a_paid_request_says_what_each_choice_does_to_the_money()
    {
        var unpaid = FakeShopApi.Job(JobStatus.NeedsAttention); var paid = Paid(600, JobStatus.NeedsAttention);
        Assert.Equal("The pages are there. The customer collects them and pays.", JobText.PrintedCaption(unpaid));
        Assert.Equal("Nothing usable came out. The request is closed and the customer is told it failed.", JobText.DidNotPrintCaption(unpaid));
        Assert.DoesNotContain("pays", JobText.PrintedCaption(paid));
        Assert.EndsWith("The payment is refunded to the customer.", JobText.DidNotPrintCaption(paid));
    }

    [Fact]
    public void A_refusal_on_a_paid_request_mentions_the_refund()
    {
        Assert.Contains("refunded", JobText.NoLongerPossible(paid: true));
        Assert.DoesNotContain("refund", JobText.NoLongerPossible(paid: false));
    }

    [Fact]
    public void No_money_wording_shouts_or_uses_a_long_dash()
    {
        var paid = Paid(600, JobStatus.NeedsAttention);
        string?[] all = [JobText.PayLabel(paid), JobText.PaidNote(paid), JobText.RefundWarning(paid), JobText.HeldForAnHour, JobText.PrintedCaption(paid), JobText.DidNotPrintCaption(paid),
            JobText.NoLongerPossible(true), .. Enum.GetValues<RefundStatus>().Select(r => JobText.RefundNote(paid with { RefundStatus = r }))];
        Assert.All(all, t => { Assert.False(string.IsNullOrWhiteSpace(t)); Assert.DoesNotContain("!", t); Assert.DoesNotContain("—", t); Assert.DoesNotContain("–", t); });
    }
}

/// <summary>UPI straight to the shop's own UPI ID: nobody but the shopkeeper sees that money, so "the customer says
/// they paid" is never shown as paid, his approval is the confirmation, and money owed back is returned by hand.</summary>
public class UpiDirectTests
{
    private const string Head = """{"shop_code":"TST001","shop_name":"Shop","contract_version":1,"jobs":[""";
    private static string Job(string more) =>
        $$"""{"job_id":"{{Guid.NewGuid()}}","order_short_code":"A91F","document_name":"cv.pdf","page_count":3,"copies":2,"color":false,"duplex":true,"page_range":null,"amount_paise":720,"status":"awaiting_approval","created_at":"2026-10-05T12:00:00+00:00","approval_expires_at":null,"attempt_count":0{{more}}}""";
    private static JobSummary One(string more) => Assert.Single(JsonSerializer.Deserialize<JobListResponse>(Head + Job(more) + "]}", Wire.Json)!.Jobs);

    private static JobSummary Upi(PaymentStatus payment, JobStatus status = JobStatus.AwaitingApproval, int paise = 1400, RefundStatus? refund = null) =>
        FakeShopApi.Job(status, code: "H7PX") with { AmountPaise = paise, PaymentRail = PaymentRail.UpiDirect, PaymentStatus = payment, RefundStatus = refund };
    private static JobSummary Verified(PaymentStatus payment, JobStatus status = JobStatus.AwaitingApproval, int paise = 1400, RefundStatus? refund = null) =>
        Upi(payment, status, paise, refund) with { PaymentRail = PaymentRail.Verified };

    [Fact]
    public void The_rail_is_read_when_absent_null_and_for_each_value_of_the_contract()
    {
        Assert.Null(One("").PaymentRail);
        Assert.Null(One(""","payment_rail":null""").PaymentRail);
        Assert.Equal(PaymentRail.UpiDirect, One(""","payment_status":"pending","payment_rail":"upi_direct" """).PaymentRail);
        Assert.Equal(PaymentRail.Verified, One(""","payment_status":"paid","payment_rail":"verified" """).PaymentRail);
    }

    [Fact]
    public void A_rail_this_version_does_not_know_reads_as_not_said_and_the_rest_of_the_poll_is_kept()
    {
        var jobs = JsonSerializer.Deserialize<JobListResponse>(Head + Job(""","payment_status":"paid","payment_rail":"something_new" """) + "," + Job(""","payment_rail":42""") + "," + Job(""","payment_rail":"upi_direct" """) + "]}", Wire.Json)!.Jobs;
        Assert.Equal([null, null, PaymentRail.UpiDirect], jobs.Select(j => j.PaymentRail));
        Assert.Equal("PAID ONLINE", JobText.PayLabel(jobs[0]));          // shown as the same status was shown before rails existed
        Assert.Equal(720, jobs[1].AmountPaise);
    }

    [Fact]
    public void The_rail_goes_back_on_the_wire_under_its_contract_name()
    {
        var json = JsonSerializer.Serialize(Upi(PaymentStatus.Pending), Wire.Json);
        Assert.Contains("\"payment_rail\":\"upi_direct\"", json);
        Assert.Equal(PaymentRail.UpiDirect, JsonSerializer.Deserialize<JobSummary>(json, Wire.Json)!.PaymentRail);
        Assert.Contains("\"payment_rail\":null", JsonSerializer.Serialize(FakeShopApi.Job(JobStatus.Approved), Wire.Json));
    }

    [Fact]
    public void Customer_says_paid_is_its_own_case_and_never_reads_as_paid()
    {
        var says = Upi(PaymentStatus.Pending, paise: 1600);
        Assert.True(JobText.SaysPaid(says));
        Assert.False(JobText.IsPaid(says));
        Assert.Equal("CUSTOMER SAYS PAID", JobText.PayLabel(says));
        Assert.Null(JobText.PaidNote(says));                               // no "Nothing to collect": that is for money that is known to be there
        Assert.Equal("Check ₹16 arrived in your UPI app (note: AutoPrint H7PX) before you approve.", JobText.UpiCheck(says));
        Assert.Equal(("Money received, approve", "Not received, reject"), (JobText.ApproveLabel(says), JobText.RejectLabel(says)));
        Assert.Equal(("Received, approve", "Not received"), (JobText.ApproveLabel(says, shortForm: true), JobText.RejectLabel(says, shortForm: true)));        // one file in an order card's list
        Assert.Equal(("Money received, approve all", "Money received, approve the other 2", "Not received, reject all"), (JobText.ApproveAllLabel(says, 3, 3), JobText.ApproveAllLabel(says, 2, 3), JobText.RejectAllLabel(says)));
        // rejecting says the money did not arrive: nothing to give back, so no second question
        Assert.Null(JobText.RefundWarning(says));
        Assert.Null(JobText.RefundWarning([says, says]));
    }

    [Fact]
    public void The_amount_to_look_for_is_the_whole_order_because_the_customer_pays_once()
    {
        var file = Upi(PaymentStatus.Pending, paise: 1000) with { OrderFiles = 3, OrderTotalPaise = 7450 };
        Assert.Equal("Check ₹74.50 arrived in your UPI app (note: AutoPrint H7PX) before you approve.", JobText.UpiCheck(file));
    }

    [Fact]
    public void Only_a_waiting_pending_request_on_the_upi_rail_says_paid()
    {
        foreach (var status in Enum.GetValues<PaymentStatus>())
            Assert.Equal(status == PaymentStatus.Pending, JobText.SaysPaid(Upi(status)));
        foreach (var status in Enum.GetValues<JobStatus>())
            Assert.Equal(status == JobStatus.AwaitingApproval, JobText.SaysPaid(Upi(PaymentStatus.Pending, status)));
        foreach (var other in new[] { Verified(PaymentStatus.Pending), Upi(PaymentStatus.Pending) with { PaymentRail = null } })
        {
            Assert.False(JobText.SaysPaid(other));
            Assert.Null(JobText.UpiCheck(other));
            Assert.Equal("Reject", JobText.RejectLabel(other, shortForm: true));
            Assert.Equal(("TO COLLECT", "Approve and print", "Approve", "Reject", "Approve and print all", "Approve and print the other 2", "Reject all"),
                (JobText.PayLabel(other), JobText.ApproveLabel(other), JobText.ApproveLabel(other, shortForm: true), JobText.RejectLabel(other), JobText.ApproveAllLabel(other, 3, 3), JobText.ApproveAllLabel(other, 2, 3), JobText.RejectAllLabel(other)));
        }
    }

    [Fact]
    public void Paid_on_the_upi_rail_says_so_and_nothing_is_collected()
    {
        var paid = Upi(PaymentStatus.Paid);
        Assert.Equal(("PAID BY UPI", "Nothing to collect", "Paid by UPI"), (JobText.PayLabel(paid), JobText.PaidNote(paid), JobText.PaidShort(paid)));
        Assert.Equal(("Approve and print", "Reject"), (JobText.ApproveLabel(paid), JobText.RejectLabel(paid)));
        var verified = Verified(PaymentStatus.Paid);
        Assert.Equal(("PAID ONLINE", "Nothing to collect", "Paid online"), (JobText.PayLabel(verified), JobText.PaidNote(verified), JobText.PaidShort(verified)));
    }

    [Fact]
    public void Rejecting_a_paid_file_says_who_gives_the_money_back()
    {
        Assert.Equal(("You will need to return ₹14 to the customer yourself.", "Yes, reject"), (JobText.RefundWarning(Upi(PaymentStatus.Paid)), JobText.RejectYes(Upi(PaymentStatus.Paid))));
        Assert.Equal("You will need to return ₹64 to the customer yourself.", JobText.RefundWarning([Upi(PaymentStatus.Paid), Upi(PaymentStatus.Paid, paise: 5000)]));
        Assert.Equal(("This will refund ₹14 to the customer.", "Yes, reject and refund"), (JobText.RefundWarning(Verified(PaymentStatus.Paid)), JobText.RejectYes(Verified(PaymentStatus.Paid))));
    }

    [Fact]
    public void Money_he_owes_back_is_said_with_that_files_amount_and_other_refund_states_do_not_break()
    {
        var owed = Upi(PaymentStatus.Paid, JobStatus.Rejected, 2750, RefundStatus.Failed);
        Assert.True(JobText.OwesMoney(owed));
        Assert.Equal("Return ₹27.50 to the customer", JobText.RefundNote(owed));
        Assert.Equal(("Refund in progress", "Refunded"), (JobText.RefundNote(owed with { RefundStatus = RefundStatus.Pending }), JobText.RefundNote(owed with { RefundStatus = RefundStatus.Refunded })));
        Assert.False(JobText.OwesMoney(owed with { RefundStatus = RefundStatus.Pending }));
        Assert.Null(JobText.RefundNote(owed with { RefundStatus = null }));
        // on the verified rail a failed refund is still a failed refund
        var verified = Verified(PaymentStatus.Paid, JobStatus.Rejected, 2750, RefundStatus.Failed);
        Assert.False(JobText.OwesMoney(verified));
        Assert.Equal("Refund failed. Settle with the customer at the counter.", JobText.RefundNote(verified));
    }

    [Fact]
    public void A_paid_upi_job_that_did_not_go_through_is_printed_again_or_the_money_is_returned()
    {
        var failed = Upi(PaymentStatus.Paid, JobStatus.Failed, 3000);
        Assert.True(JobText.CanPrintAgainBeforeRefund(failed));
        Assert.Equal("Print again, or return ₹30 to the customer.", JobText.PrintAgainNote(failed));
        Assert.Equal(JobText.HeldForAnHour, JobText.PrintAgainNote(Verified(PaymentStatus.Paid, JobStatus.Failed, 3000)));
        Assert.False(JobText.CanPrintAgainBeforeRefund(failed with { RefundStatus = RefundStatus.Failed }));

        var attention = Upi(PaymentStatus.Paid, JobStatus.NeedsAttention);
        Assert.EndsWith("You return the money to the customer.", JobText.DidNotPrintCaption(attention));
        Assert.DoesNotContain("refunded", JobText.DidNotPrintCaption(attention));
        Assert.EndsWith("It is already paid.", JobText.PrintedCaption(attention));
        Assert.EndsWith("The payment is refunded to the customer.", JobText.DidNotPrintCaption(Verified(PaymentStatus.Paid, JobStatus.NeedsAttention)));
    }

    [Fact]
    public void A_customer_says_paid_request_chimes_and_is_reminded_like_any_waiting_request()
    {
        var now = new DateTimeOffset(2026, 10, 8, 10, 0, 0, TimeSpan.Zero);
        var policy = new AlertPolicy(TimeSpan.FromMinutes(2));
        Assert.Equal(AlertKind.None, policy.Next([], now).Kind);
        var says = Upi(PaymentStatus.Pending) with { CreatedAt = now, ApprovalExpiresAt = now.AddMinutes(60) };
        var alert = policy.Next([says], now.AddSeconds(10));
        Assert.Equal((AlertKind.New, 1), (alert.Kind, alert.Count));
        Assert.Equal(AlertKind.None, policy.Next([says], now.AddMinutes(1)).Kind);
        Assert.Equal(AlertKind.Reminder, policy.Next([says], now.AddMinutes(2).AddSeconds(11)).Kind);
        Assert.Equal(AlertKind.None, policy.Next([says with { Status = JobStatus.Approved, PaymentStatus = PaymentStatus.Paid }], now.AddMinutes(10)).Kind);
    }

    [Fact]
    public void No_upi_wording_shouts_or_uses_a_long_dash()
    {
        var says = Upi(PaymentStatus.Pending); var paid = Upi(PaymentStatus.Paid, JobStatus.NeedsAttention); var owed = Upi(PaymentStatus.Paid, JobStatus.Rejected, 1400, RefundStatus.Failed);
        string?[] all = [JobText.PayLabel(says), JobText.UpiCheck(says), JobText.ApproveLabel(says), JobText.RejectLabel(says), JobText.ApproveLabel(says, shortForm: true), JobText.RejectLabel(says, shortForm: true), JobText.ApproveAllLabel(says, 3, 3), JobText.ApproveAllLabel(says, 2, 3),
            JobText.RejectAllLabel(says), JobText.PayLabel(paid), JobText.PaidShort(paid), JobText.RefundWarning(paid), JobText.RejectYes(paid), JobText.RefundNote(owed), JobText.PrintAgainNote(paid), JobText.DidNotPrintCaption(paid)];
        Assert.All(all, t => { Assert.False(string.IsNullOrWhiteSpace(t)); Assert.DoesNotContain("!", t); Assert.DoesNotContain("—", t); Assert.DoesNotContain("–", t); });
    }
}

/// <summary>Auto mode: a paid request arrives already approved. Nothing is waiting for the shopkeeper, so nothing chimes;
/// if nobody prints it and it comes back for approval, it is a waiting request like any other.</summary>
public class PaymentAlertTests
{
    private static readonly DateTimeOffset Now = new(2026, 10, 7, 10, 0, 0, TimeSpan.Zero);

    [Fact]
    public void A_request_that_arrives_already_approved_makes_no_sound_and_one_that_comes_back_for_approval_does()
    {
        var policy = new AlertPolicy(TimeSpan.FromMinutes(2));
        Assert.Equal(AlertKind.None, policy.Next([], Now).Kind);
        var auto = FakeShopApi.Job(JobStatus.Approved) with { PaymentStatus = PaymentStatus.Paid };
        Assert.Equal(AlertKind.None, policy.Next([auto], Now.AddSeconds(10)).Kind);
        Assert.Equal(AlertKind.None, policy.Next([auto with { Status = JobStatus.Printing }], Now.AddSeconds(20)).Kind);
        Assert.Equal(AlertKind.None, policy.Next([auto], Now.AddMinutes(10)).Kind);                       // however long it sits approved: no reminder

        var back = auto with { Status = JobStatus.AwaitingApproval, ApprovalExpiresAt = Now.AddMinutes(75) };
        var alert = policy.Next([back], Now.AddMinutes(15));
        Assert.Equal((AlertKind.New, 1), (alert.Kind, alert.Count));
        Assert.Equal(AlertKind.Reminder, policy.Next([back], Now.AddMinutes(17).AddSeconds(1)).Kind);     // and it is reminded like any waiting request
    }
}

/// <summary>Design gap AP-9: a job is taken from the server only when this PC has somewhere to send it.</summary>
public class NoClaimWithoutPrinterTests
{
    [Theory]
    [InlineData("")]                      // no printer chosen
    [InlineData("   ")]
    [InlineData("No Such Printer")]       // chosen once, not on this PC any more
    public async Task Without_a_usable_printer_nothing_is_claimed_and_the_job_stays_in_the_queue(string printer)
    {
        using var rig = new Rig(printer: printer);
        var claim = rig.Api.NextClaim!;
        var res = await rig.Orchestrator.RunOnceAsync(default);

        Assert.Equal((RunKind.NoJob, PrintOrchestrator.NoPrinter), (res.Kind, res.Reason));
        Assert.Empty(rig.Api.Calls);                                         // not claimed, so nothing to fail and nothing to report
        Assert.NotNull(rig.Api.NextClaim);
        Assert.Null(rig.Journal.StateOf(claim.AttemptId));
        Assert.Equal(0, rig.Spooler.SubmitCount);
        Assert.Empty(rig.Activities);

        // the shopkeeper chooses a printer: the very same job is now taken and printed, once
        rig.PrinterName = "Test Printer";
        var printed = await rig.Orchestrator.RunOnceAsync(default);
        Assert.Equal(RunKind.Completed, printed.Kind);
        Assert.Equal(["claim", "sent", "report:Completed"], rig.Api.Calls);
        Assert.Equal(1, rig.Spooler.SubmitCount);
    }

    [Fact]
    public async Task A_colour_printer_that_is_gone_stops_claiming_because_the_next_job_may_be_for_it()
    {
        using var rig = new Rig();
        var orchestrator = new PrintOrchestrator(rig.Api, rig.Spooler, rig.Spooler, rig.Journal, rig.Downloader,
            new OrchestratorOptions(rig.WorkDir, o => o.Color ? "Colour Printer" : "Test Printer"));
        Assert.Equal(PrintOrchestrator.NoPrinter, orchestrator.CannotClaim());
        Assert.Equal(RunKind.NoJob, (await orchestrator.RunOnceAsync(default)).Kind);
        Assert.Empty(rig.Api.Calls);

        rig.Spooler.Printers.Add("Colour Printer");
        Assert.Null(orchestrator.CannotClaim());
    }

    private sealed class UnreadableQueue : ISpoolerObserver
    {
        public bool PrinterExists(string printer) => throw new InvalidOperationException("spooler stopped");
        public IReadOnlyList<SpoolerJobInfo> ListJobs(string printer, string nameContains) => [];
        public void RemoveJob(string printer, int jobId) { }
    }

    [Fact]
    public async Task When_windows_cannot_say_whether_the_printer_exists_nothing_is_claimed_on_a_guess()
    {
        using var rig = new Rig();
        var orchestrator = new PrintOrchestrator(rig.Api, rig.Spooler, new UnreadableQueue(), rig.Journal, rig.Downloader,
            new OrchestratorOptions(rig.WorkDir, _ => "Test Printer"));
        var res = await orchestrator.RunOnceAsync(default);
        Assert.Equal((RunKind.NoJob, PrintOrchestrator.NoPrinter), (res.Kind, res.Reason));
        Assert.Empty(rig.Api.Calls);
    }

    [Fact]
    public async Task The_agent_keeps_polling_and_never_claims_while_an_approved_job_waits_for_a_printer()
    {
        using var rig = new Rig(printer: "");
        var approved = FakeShopApi.Job(JobStatus.Approved) with { PaymentStatus = PaymentStatus.Paid };
        rig.Api.OnPoll = _ => FakeShopApi.Queue(approved);
        var lines = new List<string>();
        var agent = new AgentService(rig.Api, rig.Orchestrator, TimeSpan.FromMilliseconds(15), log: l => { lock (lines) lines.Add(l); });
        using var cts = new CancellationTokenSource();
        var running = agent.RunAsync(cts.Token);
        for (int i = 0; i < 400 && rig.Api.PollCount < 6; i++) await Task.Delay(10);
        cts.Cancel();
        await running;

        Assert.True(rig.Api.PollCount >= 6);
        Assert.DoesNotContain("claim", rig.Api.Calls);
        Assert.Empty(rig.Api.Reports);
        Assert.True(agent.State.Online);
        Assert.Null(agent.State.LastRun);                                    // nothing failed, so nothing to tell the shopkeeper
        lock (lines) Assert.Single(lines, l => l.Contains(PrintOrchestrator.NoPrinter));     // said once in the log, not at every poll
    }
}

/// <summary>Trying a build beside the installed app: a folder and a server of its own, and no way to reach the
/// installed app's data by mistake.</summary>
public class LocalRunTests
{
    private const string AppData = @"C:\Users\shop\AppData\Local", Real = @"Local\AutoPrint.V4";

    [Fact]
    public void Nothing_asked_for_means_the_app_runs_as_installed()
    {
        Assert.Null(LocalRun.Parse(null, null, AppData, Real, out var refused));
        Assert.Null(refused);
        Assert.Null(LocalRun.Parse("  ", "", AppData, Real, out refused));
        Assert.Null(refused);
    }

    [Fact]
    public void A_folder_and_a_server_give_a_copy_with_its_own_single_instance_name()
    {
        var run = LocalRun.Parse(@"F:\ap-local\data\", "http://127.0.0.1:8000/", AppData, Real, out var refused)!;
        Assert.Null(refused);
        Assert.Equal((@"F:\ap-local\data", "http://127.0.0.1:8000"), (run.DataDir, run.ApiBaseUrl));
        Assert.StartsWith(Real + ".Local.", run.InstanceName);
        Assert.NotEqual(Real, run.InstanceName);
        Assert.Equal(run.InstanceName, LocalRun.Parse(@"f:\AP-LOCAL\data", null, AppData, Real, out _)!.InstanceName);      // the same folder is the same copy
        Assert.NotEqual(run.InstanceName, LocalRun.Parse(@"F:\ap-local\other", null, AppData, Real, out _)!.InstanceName);
        Assert.Null(LocalRun.Parse(@"F:\ap-local\data", null, AppData, Real, out _)!.ApiBaseUrl);                           // folder alone: the usual server
    }

    [Theory]
    [InlineData(@"C:\Users\shop\AppData\Local\AutoPrintV4")]
    [InlineData(@"C:\Users\shop\AppData\Local\AutoPrintV4\")]
    [InlineData(@"c:\users\shop\appdata\local\autoprintv4\test")]
    [InlineData(@"C:\Users\shop\AppData\Local\AutoPrint")]
    [InlineData(@"C:\Users\shop\AppData\Local\AutoPrint\sub")]
    [InlineData(@"C:\Users\shop\AppData\Local\Other\..\AutoPrintV4")]
    [InlineData(@"relative\folder")]
    public void The_installed_apps_own_folders_and_relative_paths_are_refused(string dir)
    {
        Assert.Null(LocalRun.Parse(dir, "http://127.0.0.1:8000", AppData, Real, out var refused));
        Assert.NotNull(refused);
    }

    [Fact]
    public void A_folder_whose_name_only_starts_like_the_installed_one_is_allowed()
    {
        Assert.NotNull(LocalRun.Parse(@"C:\Users\shop\AppData\Local\AutoPrintV4-local", null, AppData, Real, out var refused));
        Assert.Null(refused);
    }

    [Theory]
    [InlineData("127.0.0.1:8000")]
    [InlineData("ftp://127.0.0.1")]
    [InlineData("not a url")]
    public void A_server_address_that_is_not_http_is_refused_not_replaced_by_the_real_server(string url)
    {
        Assert.Null(LocalRun.Parse(@"F:\ap-local", url, AppData, Real, out var refused));
        Assert.NotNull(refused);
    }

    [Fact]
    public void A_server_address_without_a_folder_is_refused_so_the_installed_data_is_never_pointed_elsewhere()
    {
        Assert.Null(LocalRun.Parse(null, "http://127.0.0.1:8000", AppData, Real, out var refused));
        Assert.NotNull(refused);
    }

    [Fact]
    public void A_connection_saved_for_another_server_is_not_used_and_not_deleted()
    {
        var run = LocalRun.Parse(@"F:\ap-local", "http://127.0.0.1:8000", AppData, Real, out _)!;
        var live = new DeviceCredentials(Guid.NewGuid(), "not-a-real-secret", "TST001", "Shop", "https://example.invalid");
        var inner = new MemoryCredentialStore(); inner.Save(live);
        var store = new LocalRunCredentialStore(inner, run);
        Assert.Null(store.Load());
        Assert.NotNull(inner.Load());

        var local = live with { ApiBaseUrl = "http://127.0.0.1:8000/" };
        store.Save(local);
        Assert.Equal(local, store.Load());
    }
}
