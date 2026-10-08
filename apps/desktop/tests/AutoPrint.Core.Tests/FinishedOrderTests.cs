using AutoPrint.Core.Shop;

namespace AutoPrint.Core.Tests;

/// <summary>The Finished list shows the files of one order as one line. These are the rules behind that line.</summary>
public class FinishedOrderTests
{
    private static readonly DateTimeOffset Noon = new(2026, 10, 8, 12, 0, 0, TimeSpan.Zero);

    private static JobSummary File(string code, string name, JobStatus status, int paise, int orderFiles, DateTimeOffset? sent = null) =>
        new(Guid.NewGuid(), code, name, 2, 1, false, false, null, paise, status, sent ?? Noon, null, 1) { OrderFiles = orderFiles };

    [Fact]
    public void Files_of_one_order_become_one_group_where_the_first_stood_and_single_files_stay_alone()
    {
        var a1 = File("G5LT", "a.pdf", JobStatus.Completed, 400, 3);
        var solo = File("K7QA", "solo.pdf", JobStatus.Completed, 400, 1);
        var a2 = File("G5LT", "b.pdf", JobStatus.Rejected, 600, 3);
        var a3 = File("G5LT", "c.pdf", JobStatus.Completed, 200, 3);
        var groups = JobText.ByOrder([a1, solo, a2, a3]);
        Assert.Equal(2, groups.Count);
        Assert.Equal([a1, a2, a3], groups[0]);
        Assert.Equal([solo], groups[1]);
    }

    [Fact]
    public void The_same_code_used_again_by_a_later_order_is_a_different_order()
    {
        var early = File("G5LT", "old.pdf", JobStatus.Completed, 400, 2, Noon.AddHours(-3));
        var early2 = File("G5LT", "old2.pdf", JobStatus.Completed, 400, 2, Noon.AddHours(-3));
        var late = File("G5LT", "new.pdf", JobStatus.Completed, 400, 2);
        var late2 = File("G5LT", "new2.pdf", JobStatus.Cancelled, 400, 2);
        var groups = JobText.ByOrder([late, late2, early, early2]);
        Assert.Equal(2, groups.Count);
        Assert.Equal([late, late2], groups[0]);
        Assert.Equal([early, early2], groups[1]);
        Assert.NotEqual(JobText.OrderKey(late), JobText.OrderKey(early));
    }

    [Fact]
    public void Two_one_file_orders_with_the_same_code_are_never_joined()
    {
        var a = File("G5LT", "a.pdf", JobStatus.Completed, 400, 1);
        var b = File("G5LT", "b.pdf", JobStatus.Completed, 400, 1);
        Assert.Equal(2, JobText.ByOrder([a, b]).Count);
    }

    [Fact]
    public void The_line_says_how_many_files_and_how_they_ended()
    {
        JobSummary[] same = [File("G5LT", "a.pdf", JobStatus.Completed, 400, 2), File("G5LT", "b.pdf", JobStatus.Completed, 600, 2)];
        Assert.Equal(("2 files", "Sent to printer"), (JobText.FilesLine(same), JobText.OrderState(same)));

        JobSummary[] mixed = [File("G5LT", "a.pdf", JobStatus.Completed, 400, 3), File("G5LT", "b.pdf", JobStatus.Rejected, 600, 3), File("G5LT", "c.pdf", JobStatus.Completed, 200, 3)];
        Assert.Equal(("3 files", "2 of 3 sent to printer"), (JobText.FilesLine(mixed), JobText.OrderState(mixed)));

        // one file of the order is still waiting or printing, so it is not on the Finished list yet
        JobSummary[] part = [File("G5LT", "a.pdf", JobStatus.Rejected, 400, 3), File("G5LT", "b.pdf", JobStatus.Rejected, 600, 3)];
        Assert.Equal(("2 of 3 files", "Rejected"), (JobText.FilesLine(part), JobText.OrderState(part)));
    }

    [Fact]
    public void Money_owed_back_for_an_order_is_the_sum_of_its_files_that_owe_and_nothing_otherwise()
    {
        var owes1 = File("S9KE", "a.pdf", JobStatus.Rejected, 5000, 3) with { PaymentStatus = PaymentStatus.Paid, PaymentRail = PaymentRail.UpiDirect, RefundStatus = RefundStatus.Failed };
        var owes2 = File("S9KE", "b.pdf", JobStatus.Failed, 1250, 3) with { PaymentStatus = PaymentStatus.Paid, PaymentRail = PaymentRail.UpiDirect, RefundStatus = RefundStatus.Failed };
        var fine = File("S9KE", "c.pdf", JobStatus.Completed, 900, 3) with { PaymentStatus = PaymentStatus.Paid, PaymentRail = PaymentRail.UpiDirect };
        Assert.Equal("Return ₹62.50 to the customer", JobText.OwedLine([owes1, owes2, fine]));
        Assert.Null(JobText.OwedLine([fine]));
        // a refund a payment service sends by itself is not money the shop hands back
        var gateway = owes1 with { PaymentRail = PaymentRail.Verified };
        Assert.Null(JobText.OwedLine([gateway]));
    }
}
