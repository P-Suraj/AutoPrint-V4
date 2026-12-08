using AutoPrint.Core.Printing;

namespace AutoPrint.Core.Shop;

/// <summary>
/// The words and numbers the shopkeeper reads on a request. Kept here, away from the windows, so they are tested.
/// Wording rule (decision O-8): the software never says a job "printed" as a fact; only a person can say that.
/// </summary>
public static class JobText
{
    public static string Money(int paise) => paise % 100 == 0 ? $"₹{paise / 100}" : $"₹{paise / 100m:0.00}";

    public static string Plural(int n, string one, string many) => $"{n} {(n == 1 ? one : many)}";

    /// <summary>Pages of the document that will be printed (the page range applied), for one copy.</summary>
    public static int SelectedPages(JobSummary j) => PageRange.SelectedCount(j.PageRange, j.PageCount) ?? j.PageCount;

    /// <summary>Printed sides in total: selected pages times copies. This is what the price is counted in.</summary>
    public static int Sides(JobSummary j) => SelectedPages(j) * j.Copies;

    /// <summary>Sheets of paper that should come out: two sides share a sheet when printing on both sides.</summary>
    public static int Sheets(JobSummary j) => (j.Duplex ? (SelectedPages(j) + 1) / 2 : SelectedPages(j)) * j.Copies;

    public static string PaperLine(JobSummary j) =>
        $"{Plural(Sides(j), "side", "sides")} to print on {Plural(Sheets(j), "sheet", "sheets")} of paper";

    public static string Colour(JobSummary j) => j.Color ? "Colour" : "Black and white";
    public static string SidesChoice(JobSummary j) => j.Duplex ? "Both sides" : "One side";
    public static string Pages(JobSummary j) =>
        string.IsNullOrWhiteSpace(j.PageRange) ? Plural(j.PageCount, "page", "pages") : $"Pages {j.PageRange!.Trim()} of {j.PageCount}";

    /// <summary>"2 min", "1 h 05 min". Anything negative (a clock that is wrong) reads as "just now".</summary>
    public static string Span(TimeSpan t)
    {
        if (t < TimeSpan.FromMinutes(1)) return "under a minute";
        if (t < TimeSpan.FromHours(1)) return $"{(int)t.TotalMinutes} min";
        return $"{(int)t.TotalHours} h {t.Minutes:00} min";
    }

    public static string Waiting(JobSummary j, DateTimeOffset now)
    {
        var t = now - j.CreatedAt;
        return t < TimeSpan.FromMinutes(1) ? "Just arrived" : $"Waiting {Span(t)}";
    }

    /// <summary>Null when the request has no approval deadline (it is not waiting any more).</summary>
    public static string? Expiry(JobSummary j, DateTimeOffset now)
    {
        if (j.ApprovalExpiresAt is not { } at) return null;
        var left = at - now;
        return left <= TimeSpan.Zero ? "Out of time. It is being closed." : $"Expires in {Span(left)} if not approved";
    }

    /// <summary>True when little time is left to approve, so the card can show it in a warning colour.</summary>
    public static bool ExpiresSoon(JobSummary j, DateTimeOffset now) =>
        j.ApprovalExpiresAt is { } at && at - now < TimeSpan.FromMinutes(10);

    public static bool IsActive(JobStatus s) => s is JobStatus.AwaitingApproval or JobStatus.Approved or JobStatus.Printing or JobStatus.NeedsAttention;

    /// <summary>The state of a request in plain words. "Completed" is "Sent to printer": the software saw the job leave
    /// the Windows print queue, it did not see paper.</summary>
    public static string State(JobStatus s) => s switch
    {
        JobStatus.AwaitingApproval => "Waiting for you",
        JobStatus.Approved => "Approved, prints next",
        JobStatus.Printing => "Printing now",
        JobStatus.NeedsAttention => "Needs your attention",
        JobStatus.Completed => "Sent to printer",
        JobStatus.Failed => "Did not go through",
        JobStatus.Rejected => "Rejected",
        JobStatus.Cancelled => "Cancelled by customer",
        JobStatus.Expired => "Not approved in time",
        JobStatus.AwaitingPayment => "Waiting for payment",
        _ => s.ToString(),
    };

    /// <summary>"Today 3:42 PM" / "Yesterday 6:10 PM" in the PC's own time zone.</summary>
    public static string When(DateTimeOffset at, DateTimeOffset now)
    {
        var local = at.ToLocalTime(); var today = now.ToLocalTime().Date;
        var time = local.ToString("h:mm tt", System.Globalization.CultureInfo.InvariantCulture);
        return local.Date == today ? "Today " + time : local.Date == today.AddDays(-1) ? "Yesterday " + time
            : local.ToString("d MMM ", System.Globalization.CultureInfo.InvariantCulture) + time;
    }

    /// <summary>For a request whose order has more than one file: how many, and what the whole order comes to.
    /// Null for the usual one-file order. The total is missing when the server is older than this app.</summary>
    public static (string Files, string? Total)? OrderLine(JobSummary j) => j.OrderFiles <= 1 ? null
        : ($"One of {j.OrderFiles} files in this order", j.OrderTotalPaise is { } paise ? $"Order total {Money(paise)}" : null);

    /// <summary>Where a request came from, for one that did not come through the website: "WhatsApp" or "Other app".
    /// Null for the website and for a server too old to say, so those cards look as they always have.</summary>
    public static string? Source(JobSummary j) => j.Source?.Trim().ToLowerInvariant() switch
    {
        null or "" or "web" => null,
        "whatsapp" => "WhatsApp",
        _ => "Other app",
    };

    /// <summary>Who sent it ("Ravi ··4821"), on one line. Only for requests that did not come through the website.</summary>
    public static string? Sender(JobSummary j) => Source(j) is null ? null : Flatten(j.SenderLabel, 60);

    /// <summary>The customer's caption as plain words on one line, cut to 200 characters, and marked as theirs so it is
    /// never read as something AutoPrint says. Null when there is none.</summary>
    public static string? Note(JobSummary j) => Flatten(j.Note, 200) is { } n ? $"Customer wrote: “{n}”" : null;

    /// <summary>Untrusted text made safe to show on one line: line breaks, tabs and other control characters become one
    /// space, invisible formatting characters (right-to-left overrides, zero-width spaces) are dropped, and the text is
    /// cut to <paramref name="max"/> characters without splitting an emoji or accented letter. Null when nothing is left.</summary>
    public static string? Flatten(string? text, int max)
    {
        if (string.IsNullOrWhiteSpace(text)) return null;
        var sb = new System.Text.StringBuilder(Math.Min(text.Length, max * 2));
        bool space = false;
        foreach (char c in text)
        {
            if (char.IsWhiteSpace(c) || char.IsControl(c)) { space = sb.Length > 0; continue; }
            if (c != '‍' && char.GetUnicodeCategory(c) == System.Globalization.UnicodeCategory.Format) continue;   // keep the joiner inside emoji
            if (space) { sb.Append(' '); space = false; }
            sb.Append(c);
        }
        if (sb.Length == 0) return null;
        var flat = sb.ToString();
        var info = new System.Globalization.StringInfo(flat);
        return info.LengthInTextElements <= max ? flat : info.SubstringByTextElements(0, max - 1).TrimEnd() + "…";
    }

    // ---------------------------------------------------------------- finished requests, one line per order
    /// <summary>The Finished list shows the files of one order together, like the Requests list does. An order's 4-character
    /// code is used again once the order has ended, so the code alone does not say which order a file belongs to: the files of
    /// one order were all sent at the same instant, and that instant is part of the key. The order of the rows is kept (the
    /// group stands where its first file stood). A one-file order is a group of one.</summary>
    public static IReadOnlyList<IReadOnlyList<JobSummary>> ByOrder(IEnumerable<JobSummary> rows)
    {
        var groups = new List<IReadOnlyList<JobSummary>>();
        var open = new Dictionary<string, List<JobSummary>>();
        foreach (var j in rows)
        {
            if (j.OrderFiles <= 1) { groups.Add([j]); continue; }
            if (!open.TryGetValue(OrderKey(j), out var g)) { g = []; open[OrderKey(j)] = g; groups.Add(g); }
            g.Add(j);
        }
        return groups;
    }

    public static string OrderKey(JobSummary j) => $"{j.OrderShortCode}|{j.CreatedAt.UtcTicks}";

    /// <summary>"3 files", or "2 of 3 files" while the order's other files are still waiting or printing.</summary>
    public static string FilesLine(IReadOnlyList<JobSummary> files) =>
        files.Count >= files[0].OrderFiles ? Plural(files.Count, "file", "files") : $"{files.Count} of {files[0].OrderFiles} files";

    /// <summary>One line for how an order's files ended. All the same: that state. Otherwise the commonest one with its
    /// count ("2 of 3 sent to printer"); "View files" shows each.</summary>
    public static string OrderState(IReadOnlyList<JobSummary> files)
    {
        var top = files.GroupBy(f => f.Status).OrderByDescending(g => g.Count()).First();
        var words = State(top.Key);
        return top.Count() == files.Count ? words : $"{top.Count()} of {files.Count} {char.ToLowerInvariant(words[0])}{words[1..]}";
    }

    /// <summary>What the shop owes back for the files of one order (paid to its own UPI ID), or null.</summary>
    public static string? OwedLine(IReadOnlyList<JobSummary> files) =>
        files.Where(OwesMoney).Sum(f => f.AmountPaise) is > 0 and var paise ? $"Return {Money(paise)} to the customer" : null;

    // ---------------------------------------------------------------- online payment
    /// <summary>The order of this request was paid online: nothing is collected at the counter. Anything else
    /// (not required, or a server that does not say) is collected at the counter as before.</summary>
    public static bool IsPaid(JobSummary j) => j.PaymentStatus == PaymentStatus.Paid;

    /// <summary>The customer pays straight to the shop's own UPI ID. No service confirms that money: only the
    /// shopkeeper can see it arrive, and money owed back is returned by him, by hand.</summary>
    public static bool IsUpi(JobSummary j) => j.PaymentRail == PaymentRail.UpiDirect;

    /// <summary>A waiting request whose customer says they paid by UPI. Nothing confirms it. The shopkeeper looks in
    /// his own UPI app, and his approval is the confirmation. This is never "paid".</summary>
    public static bool SaysPaid(JobSummary j) => IsUpi(j) && j.Status == JobStatus.AwaitingApproval && j.PaymentStatus == PaymentStatus.Pending;

    /// <summary>The small heading above the amount on a card.</summary>
    public static string PayLabel(JobSummary j) => SaysPaid(j) ? "CUSTOMER SAYS PAID" : !IsPaid(j) ? "TO COLLECT" : IsUpi(j) ? "PAID BY UPI" : "PAID ONLINE";

    /// <summary>Beside the amount of a paid request in the Finished list.</summary>
    public static string PaidShort(JobSummary j) => IsUpi(j) ? "Paid by UPI" : "Paid online";

    /// <summary>The line under the amount of a paid request, so nobody asks the customer for money twice. Null when unpaid.</summary>
    public static string? PaidNote(JobSummary j) => IsPaid(j) ? "Nothing to collect" : null;

    /// <summary>What to look for before approving a "customer says paid" request. The customer pays the whole order in
    /// one UPI payment, so the amount is the order's total (for a one-file order, that file's price). Null for any other request.</summary>
    public static string? UpiCheck(JobSummary j) => !SaysPaid(j) ? null
        : $"Check {Money(j.OrderFiles > 1 && j.OrderTotalPaise is { } total ? total : j.AmountPaise)} arrived in your UPI app (note: AutoPrint {j.OrderShortCode}) before you approve.";

    /// <summary>The approve button of one request. On a "customer says paid" request, approving says the money arrived.
    /// The short form is for one file in the list of an order card, where three buttons share a narrow row.</summary>
    public static string ApproveLabel(JobSummary j, bool shortForm = false) =>
        SaysPaid(j) ? (shortForm ? "Received, approve" : "Money received, approve") : shortForm ? "Approve" : "Approve and print";

    /// <summary>The reject button of one request. On a "customer says paid" request, rejecting says the money did not arrive.</summary>
    public static string RejectLabel(JobSummary j, bool shortForm = false) => !SaysPaid(j) ? "Reject" : shortForm ? "Not received" : "Not received, reject";

    /// <summary>The approve button of an order card: all its waiting files, or the ones not being answered already.</summary>
    public static string ApproveAllLabel(JobSummary j, int free, int files) => SaysPaid(j)
        ? (free == files ? "Money received, approve all" : $"Money received, approve the other {free}")
        : (free == files ? "Approve and print all" : $"Approve and print the other {free}");

    public static string RejectAllLabel(JobSummary j) => SaysPaid(j) ? "Not received, reject all" : "Reject all";

    /// <summary>What the shopkeeper is told before rejecting paid files. Verified payment: their amount is refunded by
    /// itself. UPI to the shop: nothing is refunded by itself, he returns it. Null when none of them is paid (a
    /// "customer says paid" request is not paid), and then rejecting needs no second click.</summary>
    public static string? RefundWarning(IEnumerable<JobSummary> files)
    {
        var paid = files.Where(IsPaid).ToList();
        if (paid.Count == 0) return null;
        var sum = Money(paid.Sum(f => f.AmountPaise));
        return paid.Any(IsUpi) ? $"You will need to return {sum} to the customer yourself." : $"This will refund {sum} to the customer.";
    }
    public static string? RefundWarning(JobSummary j) => RefundWarning([j]);

    /// <summary>The button that confirms rejecting paid files. It promises a refund only where one happens by itself.</summary>
    public static string RejectYes(IEnumerable<JobSummary> files) => files.Any(f => IsPaid(f) && IsUpi(f)) ? "Yes, reject" : "Yes, reject and refund";
    public static string RejectYes(JobSummary j) => RejectYes([j]);

    /// <summary>The shopkeeper owes this file's amount to the customer and has to hand it back himself: the server
    /// reports that as a "failed" refund on the UPI rail, because nothing can send the money for him.</summary>
    public static bool OwesMoney(JobSummary j) => IsUpi(j) && j.RefundStatus == RefundStatus.Failed;

    /// <summary>Where the money of a finished request stands, when it is going back. Null when no refund is involved.</summary>
    public static string? RefundNote(JobSummary j) => j.RefundStatus switch
    {
        RefundStatus.Failed when IsUpi(j) => $"Return {Money(j.AmountPaise)} to the customer",
        RefundStatus.Pending => "Refund in progress",
        RefundStatus.Refunded => "Refunded",
        RefundStatus.Failed => "Refund failed. Settle with the customer at the counter.",
        _ => null,
    };

    /// <summary>A paid request whose print did not go through, with the money not yet on its way back: the shopkeeper
    /// has one hour to print it again. After that the server refunds it and refuses "Print again".</summary>
    public static bool CanPrintAgainBeforeRefund(JobSummary j) => j.Status == JobStatus.Failed && IsPaid(j) && j.RefundStatus is null;

    public const string HeldForAnHour = "The payment is held for one hour. Print again before then, or it is refunded to the customer.";

    /// <summary>Beside "Print again" on a paid request that did not go through.</summary>
    public static string PrintAgainNote(JobSummary j) => IsUpi(j) ? $"Print again, or return {Money(j.AmountPaise)} to the customer." : HeldForAnHour;

    /// <summary>Under "It printed" on a request that needs attention.</summary>
    public static string PrintedCaption(JobSummary j) => IsPaid(j)
        ? "The pages are there. The customer collects them. It is already paid."
        : "The pages are there. The customer collects them and pays.";

    /// <summary>Under "It did not print" on a request that needs attention.</summary>
    public static string DidNotPrintCaption(JobSummary j) =>
        "Nothing usable came out. The request is closed and the customer is told it failed."
        + (!IsPaid(j) ? "" : IsUpi(j) ? " You return the money to the customer." : " The payment is refunded to the customer.");

    /// <summary>The server refused an answer because the request is not in a state for it any more.</summary>
    public static string NoLongerPossible(bool paid) => paid
        ? "That request has changed: the customer may have cancelled it, it was already answered, or its payment is being refunded. Nothing was changed."
        : "That request has changed: the customer may have cancelled it, or it was already answered. Nothing was changed.";

    private static string Fold(string s) => new(s.Where(char.IsLetterOrDigit).Select(char.ToUpperInvariant).ToArray());

    /// <summary>Find by order code (spaces, dashes and letter case ignored) or by part of the document name.</summary>
    public static bool Matches(JobSummary j, string? query)
    {
        if (string.IsNullOrWhiteSpace(query)) return true;
        var q = Fold(query);
        if (q.Length == 0) return false;
        return Fold(j.OrderShortCode).Contains(q) || j.DocumentName.Contains(query.Trim(), StringComparison.OrdinalIgnoreCase);
    }
}

/// <param name="What">What happened, as far as the software saw it.</param>
/// <param name="Check">What the shopkeeper should look at or do next.</param>
public sealed record FailureText(string What, string Check)
{
    public string Both => What + " " + Check;
}

/// <summary>
/// Plain words for every reason a print run can end without "sent to printer" (the reason codes of OutcomeRules,
/// PrintOrchestrator, HttpDownloader and SumatraEngine). Each says what the software saw and what to check. It never
/// says paper did or did not come out: the software watches the Windows print queue, not the tray.
/// </summary>
public static class FailureWords
{
    private const string Resend = "The customer is told it failed and can send the file again.";
    private const string TestPage = "Print a test page from Settings to see whether the printer answers.";

    /// <param name="reason">The reason code of the run.</param>
    /// <param name="detail">What the print program itself said (engine_timeout, exit_code_1, ...), when there is one.</param>
    /// <param name="printerMakesFile">The printer used does not print on paper.</param>
    /// <param name="printerPrompts">The printer used opens a window and waits for a person.</param>
    public static FailureText For(string? reason, string? detail = null, bool printerMakesFile = false, bool printerPrompts = false)
    {
        string notPaper = printerPrompts
            ? "The printer chosen in Settings does not print on paper: it makes a file and may have opened a window that nobody answered. Choose your real printer in Settings. "
            : printerMakesFile ? "The printer chosen in Settings makes a file, not paper. Choose your real printer in Settings. " : "";
        if (detail == "page_range_invalid") reason = detail;
        switch (reason)
        {
            case "engine_failed_nothing_in_spooler" when detail == "engine_timeout":
                return new("The document was handed to Windows, but it never reached the printer's queue and AutoPrint stopped waiting.",
                    notPaper.Length > 0 ? notPaper + Resend
                    : "Look for a window on this computer that is waiting for an answer, and check that the printer is switched on and connected. " + Resend);
            case "engine_failed_nothing_in_spooler" when detail == "file_missing":
                return new("The customer's file was gone from this computer before it could be printed. Nothing was sent to the printer.",
                    "Antivirus may have removed it. " + Resend);
            case "engine_failed_nothing_in_spooler" when detail == "printer_not_found":
            case "printer_not_found":
                return new("The printer chosen in Settings is not installed on this computer any more. Nothing was sent to it.",
                    "Choose a printer in Settings. " + Resend);
            case "engine_failed_nothing_in_spooler" when detail == "sumatra_missing_or_not_the_portable_build":
            case "sumatra_missing_or_not_the_portable_build":
                return new("The part of AutoPrint that sends documents to the printer is missing or damaged. Nothing was sent to the printer.",
                    "Antivirus may have removed it. Install AutoPrint again. " + Resend);
            case "engine_failed_nothing_in_spooler":
                return new("Windows did not take the document for printing. Nothing reached the printer's queue.",
                    notPaper + TestPage + " If the test page comes out, this file may be one that cannot be printed. " + Resend);
            case "engine_failed_but_job_in_spooler":
                return new("The print program stopped with an error, but a job for this document is in the printer's queue.",
                    "Look at the printer: pages may still come out. If the job is stuck, cancel it in the Windows print queue before you print again.");
            case "job_never_seen_in_spooler":
                return new("The document was sent, but AutoPrint never saw it in the printer's queue. It may have gone through too fast to be seen, or not at all.",
                    notPaper + "Look in the printer's tray before you choose.");
            case "cancelled_at_printer_before_any_page":
                return new("The job was cancelled in the Windows print queue before any page was printed.",
                    "If nobody here cancelled it, check the printer. " + Resend);
            case "spooler_error_flag":
                return new("Windows reported a problem with the printer while this was printing, such as no paper, a paper jam or the printer going offline.",
                    "Put the printer right, then count the pages in the tray: some may have come out.");
            case "still_in_queue_when_wait_ended":
                return new("The job was still waiting in the printer's queue when AutoPrint stopped watching it.",
                    "It may still print. Check that the printer is switched on, not paused and has paper. If you print it again while the old job is still there, it can come out twice.");
            case "no_printing_progress_observed":
                return new("The job left the printer's queue, but Windows never showed it as printing.",
                    notPaper + "Look in the printer's tray before you choose.");
            case "server_refused_completed_evidence":
                return new("The job left the printer's queue, but what AutoPrint saw was not enough to be sure it was printed.",
                    "Look in the printer's tray before you choose.");
            case "page_range_invalid":
                return new("The pages the customer asked for could not be read as a page range, so nothing was printed: printing every page instead would have been wrong.",
                    "Ask the customer which pages they want and to send the file again. If it happens again, call support.");
            case "journal_unavailable":
                return new("AutoPrint could not write its print record on this computer, so it did not print. Nothing was sent to the printer.",
                    "Restart the computer. If it happens again, call support. " + Resend);
            case "download_timeout" or "download_unreachable":
                return new("The customer's file could not be downloaded to this computer. Nothing was sent to the printer.",
                    "Check the internet connection. " + Resend);
            case "download_sha256_mismatch" or "download_size_mismatch" or "download_larger_than_expected":
                return new("The file that arrived was not the same as the one the customer sent, so it was not printed.",
                    Resend + " If it happens again, call support.");
            case "download_io_error":
                return new("The customer's file could not be saved on this computer. Nothing was sent to the printer.",
                    "Check that the disk is not full. " + Resend);
            case { } r when r.StartsWith("download_http_", StringComparison.Ordinal):
                return new("The customer's file was no longer available to download. Nothing was sent to the printer.", Resend);
            case "lease_lost_before_print":
                return new("Getting the file took so long that the request was taken back before printing started. Nothing was sent to the printer.",
                    "Check the internet connection, then look at the request again: it may be waiting for your attention.");
            case "offline_before_print":
                return new("The internet connection was lost just before printing started. Nothing was sent to the printer.",
                    "Check the internet connection. " + Resend);
            case "agent_restarted_before_print":
                return new("AutoPrint was closed, or this computer was switched off, before this was sent to the printer. Nothing was sent.", Resend);
            case "agent_restarted_after_print_intent":
                return new("AutoPrint was closed, or this computer went to sleep or lost power, while this was being sent to the printer.",
                    "It may or may not have printed. Look in the printer's tray before you choose.");
            case "stale_attempt":
                return new("This computer lost contact with AutoPrint for too long while this was printing, so the result could not be recorded.",
                    "It may or may not have printed. Look in the printer's tray before you choose.");
            case "report_undelivered":
                return new("The internet connection was lost before the result of this print could be recorded. AutoPrint sends it when the connection is back.",
                    "Look in the printer's tray to see whether it came out.");
            default:
                return new("AutoPrint could not confirm what happened to this print.", "Look at the printer and its tray before you choose.");
        }
    }
}

public enum AlertKind { None, New, Reminder }

/// <param name="Count">New: how many requests are new. Reminder: how many are still waiting.</param>
public sealed record Alert(AlertKind Kind, int Count, string? FirstDocument)
{
    public static readonly Alert Nothing = new(AlertKind.None, 0, null);
}

/// <summary>
/// Decides when the shop PC should make itself noticed. One alert for any number of requests that arrive together,
/// then a reminder at a steady interval while something is still waiting for an answer. Never more than one alert
/// per interval, so there is no alert storm. Requests that were already waiting when the app started are not "new":
/// the first look is silent (the shopkeeper has just opened the app and sees them), and the reminder follows after
/// one interval if they are still unanswered.
/// The reminder ends by itself. It counts only requests that can still be answered: one whose time to approve has run
/// out is no longer reminded about, and while there is no internet nothing is said at all, because the list on screen is
/// then an old one and no answer can be sent. So a PC left on overnight without a connection stays quiet.
/// </summary>
public sealed class AlertPolicy(TimeSpan? remindEvery = null)
{
    private readonly TimeSpan _remindEvery = remindEvery ?? TimeSpan.FromMinutes(2);
    private readonly HashSet<Guid> _seen = [];
    private DateTimeOffset _last = DateTimeOffset.MinValue;
    private bool _started;
    private int _reminders;          // since the last new request: the first three come one interval apart, later ones five
    private const int QuickReminders = 3;

    /// <param name="now">This PC's clock: used only to space the alerts.</param>
    /// <param name="serverNow">The server's clock carried forward, to tell whether a request can still be approved. Defaults to <paramref name="now"/>.</param>
    /// <param name="online">False while the server cannot be reached: the list is then not current.</param>
    public Alert Next(IReadOnlyList<JobSummary> jobs, DateTimeOffset now, DateTimeOffset? serverNow = null, bool online = true)
    {
        if (!online) return Alert.Nothing;
        var waiting = jobs.Where(j => j.Status == JobStatus.AwaitingApproval).ToList();
        var open = waiting.Where(j => j.ApprovalExpiresAt is not { } ends || ends > (serverNow ?? now)).ToList();
        var fresh = open.Where(j => !_seen.Contains(j.JobId)).ToList();
        _seen.IntersectWith(waiting.Select(j => j.JobId));           // answered requests are forgotten, so this never grows
        foreach (var j in fresh) _seen.Add(j.JobId);
        if (!_started) { _started = true; _last = now; return Alert.Nothing; }
        if (open.Count == 0) { _reminders = 0; return Alert.Nothing; }
        if (fresh.Count > 0) { _last = now; _reminders = 0; return new(AlertKind.New, fresh.Count, fresh[^1].DocumentName); }
        // A shopkeeper who has not answered after three reminders is busy or away: keep reminding, but far less often,
        // so the counter is not filled with a chime every two minutes for the whole hour a request can wait.
        var gap = _reminders < QuickReminders ? _remindEvery : _remindEvery * 5;
        if (now - _last >= gap || now < _last) { _last = now; _reminders++; return new(AlertKind.Reminder, open.Count, null); }
        return Alert.Nothing;
    }
}
