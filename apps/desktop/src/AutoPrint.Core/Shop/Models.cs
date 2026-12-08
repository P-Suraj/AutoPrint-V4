using System.Text.Json;
using System.Text.Json.Serialization;

namespace AutoPrint.Core.Shop;

// Wire types for the shop-side API. Names follow contracts/openapi.json (snake_case). A contract test
// (ContractTests) fails if any of these drifts from the API schema, so they cannot silently diverge.

public static class Wire
{
    public static readonly JsonSerializerOptions Json = new()
    {
        PropertyNamingPolicy = JsonNamingPolicy.SnakeCaseLower,
        DefaultIgnoreCondition = JsonIgnoreCondition.Never,
        Converters = { new JsonStringEnumConverter(JsonNamingPolicy.SnakeCaseLower) },
    };
}

/// <summary>AwaitingPayment: the customer has not paid yet. The server never sends such a request to the shop; if one
/// ever arrives it is dropped from the list (see ShopApi.PollAsync), because there is nothing a shopkeeper can do with it.</summary>
public enum JobStatus { AwaitingApproval, Approved, Printing, Completed, Failed, NeedsAttention, Rejected, Cancelled, Expired, AwaitingPayment }
/// <summary>The payment of the request's whole order. Paid: paid online, collect nothing. NotRequired or missing: collect at the counter.</summary>
public enum PaymentStatus { NotRequired, Pending, Paid, Failed, Refunded }
/// <summary>Set when this file's price is going back to the customer.</summary>
public enum RefundStatus { Pending, Refunded, Failed }
/// <summary>How the money of an online order reaches the shop. Verified: a payment service confirms it and refunds by
/// itself. UpiDirect: straight to the shop's own UPI ID; "pending" on a waiting request then means "the customer says
/// they paid", the shopkeeper's approval is the confirmation, and money owed back is returned by hand.</summary>
public enum PaymentRail { UpiDirect, Verified }
public enum Outcome { Completed, Failed, Uncertain }
public enum Resolution { Completed, Failed, Retry }

public sealed record PrintOptions(int Copies, bool Color, bool Duplex, string? PageRange);

/// <param name="Source">"web", "whatsapp" or "intake" (docs/INTAKE_DESIGN.md). Kept as text, not an enum, so a source this
/// app does not know yet cannot break the poll. A server older than intake sends nothing, which means "web".</param>
/// <param name="SenderLabel">Who sent it, e.g. "Ravi ··4821". Comes from the customer's message: untrusted text.</param>
/// <param name="Note">The customer's caption. Untrusted text, shown only through JobText.Note.</param>
public sealed record JobSummary(
    Guid JobId, string OrderShortCode, string DocumentName, int PageCount, int Copies, bool Color, bool Duplex,
    string? PageRange, int AmountPaise, JobStatus Status, DateTimeOffset CreatedAt, DateTimeOffset? ApprovalExpiresAt,
    int AttemptCount, int OrderFiles = 1, int? OrderTotalPaise = null,
    string? Source = null, string? SenderLabel = null, string? Note = null,
    PaymentStatus? PaymentStatus = null, RefundStatus? RefundStatus = null,
    [property: JsonConverter(typeof(PaymentRailReader))] PaymentRail? PaymentRail = null);

/// <summary>Reads payment_rail without letting a value this version does not know take the whole poll down: a rail
/// added by a newer server reads as "not said" (null), and the request is then shown as the same payment status was
/// shown before rails existed. Every other enum on the wire still fails loudly on an unknown value.</summary>
public sealed class PaymentRailReader : JsonConverter<PaymentRail?>
{
    public override PaymentRail? Read(ref Utf8JsonReader reader, Type typeToConvert, JsonSerializerOptions options)
    {
        if (reader.TokenType != JsonTokenType.String) { reader.Skip(); return null; }
        return reader.GetString() switch { "upi_direct" => PaymentRail.UpiDirect, "verified" => PaymentRail.Verified, _ => null };
    }

    public override void Write(Utf8JsonWriter writer, PaymentRail? value, JsonSerializerOptions options)
    {
        if (value is { } rail) writer.WriteStringValue(rail == PaymentRail.UpiDirect ? "upi_direct" : "verified"); else writer.WriteNullValue();
    }
}

public sealed record JobListResponse(string ShopCode, string ShopName, IReadOnlyList<JobSummary> Jobs, int ContractVersion, WakeChannel? Wake = null);

/// <summary>Where to listen for "poll now" signals (Supabase Realtime). Absent when the server cannot send them.</summary>
public sealed record WakeChannel(string Url, string Key, string Topic);

public sealed record DocumentAccess(string DownloadUrl, string Sha256, long ByteSize, int? PageCount);

public sealed record ClaimResponse(
    string Status, Guid? JobId, Guid? AttemptId, string? AttemptToken, string? SpoolerJobName,
    DateTimeOffset? LeaseExpiresAt, DocumentAccess? Document, PrintOptions? Options);

public sealed record AttemptAuth(string AttemptToken);
public sealed record RenewRequest(string AttemptToken, int LeaseSeconds);
public sealed record OutcomeRequest(string AttemptToken, Outcome Outcome, IDictionary<string, object?> Evidence);
public sealed record OutcomeResponse(JobStatus JobStatus);
public sealed record LeaseResponse(DateTimeOffset LeaseExpiresAt);
public sealed record AckResponse(string Status);
public sealed record JobStatusResponse(Guid JobId, JobStatus Status);
public sealed record RejectRequest(string? Reason);
public sealed record ResolveRequest(Resolution Resolution, string? Note);
public sealed record EnrollRequest(string EnrollmentCode, string DisplayName);
public sealed record EnrollResponse(Guid DeviceId, string DeviceSecret, string ShopCode, string ShopName);

/// <summary>What the rest of the app works with: no wire details.</summary>
public sealed record Claim(
    Guid JobId, Guid AttemptId, string AttemptToken, string SpoolerJobName, DateTimeOffset LeaseExpiresAt,
    string DownloadUrl, string Sha256, long Bytes, int PageCount, PrintOptions Options);

/// <param name="At">When the reply arrived, by this PC's clock.</param>
/// <param name="ServerNow">The server's own clock at that moment (HTTP Date header), so waiting and expiry times
/// stay right on a PC whose clock is wrong.</param>
/// <param name="Wake">Where to listen for wake signals, as the server said in this poll.</param>
public sealed record QueueSnapshot(string ShopCode, string ShopName, IReadOnlyList<JobSummary> Jobs, DateTimeOffset At, DateTimeOffset? ServerNow = null,
                                   WakeChannel? Wake = null);
