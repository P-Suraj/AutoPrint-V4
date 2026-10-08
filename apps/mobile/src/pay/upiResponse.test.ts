// What UPI apps hand back, in every spelling we know of, and what we make of it. Nothing here is proof of payment.
import { cleanRef, parseUpiResult } from "./upiResponse";

const OK = -1;
const CANCELED = 0;
const response = (text: string, resultCode = OK) => ({ resultCode, extra: { response: text } });

describe("the UPI app's answer", () => {
  it("success, as the specification spells it, with the bank's reference first", () => {
    expect(parseUpiResult(response("txnId=AXI123&responseCode=00&Status=SUCCESS&txnRef=abc123&ApprovalRefNo=412345678901")))
      .toEqual({ kind: "success", ref: "412345678901" });
  });

  it("reads keys and values in any case", () => {
    expect(parseUpiResult(response("TXNID=T1&STATUS=success&TXNREF=R1"))).toEqual({ kind: "success", ref: "T1" });
    expect(parseUpiResult(response("txnid=T2&status=Success"))).toEqual({ kind: "success", ref: "T2" });
    expect(parseUpiResult(response("Status=SUCCESS&approvalrefno=A9"))).toEqual({ kind: "success", ref: "A9" });
    expect(parseUpiResult(response("status=SUCCESS&txnRef=ours24"))).toEqual({ kind: "success", ref: "ours24" });
  });

  it("success with no reference at all is still success", () => {
    expect(parseUpiResult(response("Status=SUCCESS"))).toEqual({ kind: "success", ref: null });
    expect(parseUpiResult(response("Status=SUCCESS&txnId=null&ApprovalRefNo=&txnRef=undefined"))).toEqual({ kind: "success", ref: null });
  });

  it("falls to the next reference when the better one is empty", () => {
    expect(parseUpiResult(response("Status=SUCCESS&ApprovalRefNo=null&txnId=PTM77&txnRef=x1"))).toEqual({ kind: "success", ref: "PTM77" });
    expect(parseUpiResult(response("Status=SUCCESS&ApprovalRefNo=NA&txnId=&txnRef=x1"))).toEqual({ kind: "success", ref: "x1" });
  });

  it("failure, however it is spelled", () => {
    for (const s of ["FAILURE", "failure", "Failure", "FAILED", "failed"]) {
      expect(parseUpiResult(response(`txnId=T1&responseCode=ZM&Status=${s}&txnRef=R1`))).toEqual({ kind: "failed" });
    }
    expect(parseUpiResult(response("Status=FAILURE", CANCELED))).toEqual({ kind: "failed" });
  });

  it("submitted is pending, and keeps its reference", () => {
    expect(parseUpiResult(response("txnId=T5&Status=SUBMITTED&txnRef=R5"))).toEqual({ kind: "pending", ref: "T5" });
    expect(parseUpiResult(response("status=pending"))).toEqual({ kind: "pending", ref: null });
  });

  it("cancelled only when the result says cancelled and nothing was said", () => {
    expect(parseUpiResult({ resultCode: CANCELED })).toEqual({ kind: "cancelled" });
    expect(parseUpiResult({ resultCode: CANCELED, extra: {} })).toEqual({ kind: "cancelled" });
    expect(parseUpiResult({ resultCode: CANCELED, extra: { response: "" }, data: "" })).toEqual({ kind: "cancelled" });
    expect(parseUpiResult({ resultCode: CANCELED, extra: { somethingElse: "x" } })).toEqual({ kind: "cancelled" });
  });

  it("an app that says nothing at all is unknown, never a guess", () => {
    expect(parseUpiResult({ resultCode: OK })).toEqual({ kind: "unknown" });
    expect(parseUpiResult({ resultCode: OK, extra: {} })).toEqual({ kind: "unknown" });
    expect(parseUpiResult({ resultCode: OK, extra: { response: "" } })).toEqual({ kind: "unknown" });
    expect(parseUpiResult({ resultCode: 1 })).toEqual({ kind: "unknown" });
    expect(parseUpiResult({})).toEqual({ kind: "unknown" });
    expect(parseUpiResult(null)).toEqual({ kind: "unknown" });
    expect(parseUpiResult(undefined)).toEqual({ kind: "unknown" });
  });

  it("a reference or a code without a status is unknown: a code is not a status", () => {
    expect(parseUpiResult(response("txnId=T1&responseCode=00&txnRef=R1"))).toEqual({ kind: "unknown" });
    expect(parseUpiResult(response("responseCode=00", CANCELED))).toEqual({ kind: "unknown" });
    expect(parseUpiResult(response("Status=&txnId=T1"))).toEqual({ kind: "unknown" });
    expect(parseUpiResult(response("Status=DONE"))).toEqual({ kind: "unknown" });
    expect(parseUpiResult(response("Status=SUCCESSFULLY_FAILED"))).toEqual({ kind: "unknown" });
  });

  it("reads values an app put in separate extras, or in the result's data", () => {
    expect(parseUpiResult({ resultCode: OK, extra: { Status: "SUCCESS", txnId: "GP1", responseCode: "00" } })).toEqual({ kind: "success", ref: "GP1" });
    expect(parseUpiResult({ resultCode: OK, extra: { status: "FAILURE" } })).toEqual({ kind: "failed" });
    expect(parseUpiResult({ resultCode: OK, data: "upi://pay?txnId=D1&Status=SUCCESS" })).toEqual({ kind: "success", ref: "D1" });
    expect(parseUpiResult({ resultCode: OK, data: "Status=SUBMITTED&ApprovalRefNo=77" })).toEqual({ kind: "pending", ref: "77" });
    expect(parseUpiResult({ resultCode: OK, extra: { Response: "Status=SUCCESS&txnId=R9" } })).toEqual({ kind: "success", ref: "R9" });
    expect(parseUpiResult({ resultCode: OK, extra: { ApprovalRefNo: 412345 as unknown as string, Status: "SUCCESS" } })).toEqual({ kind: "success", ref: "412345" });
  });

  it("the response string is believed before loose extras, and the first of a repeated key wins", () => {
    expect(parseUpiResult({ resultCode: OK, extra: { response: "Status=FAILURE", Status: "SUCCESS" } })).toEqual({ kind: "failed" });
    expect(parseUpiResult(response("Status=FAILURE&Status=SUCCESS"))).toEqual({ kind: "failed" });
  });

  it("percent-encoded and padded values are read", () => {
    expect(parseUpiResult(response("Status=%20SUCCESS%20&txnId=AB%2D12+34"))).toEqual({ kind: "success", ref: "AB1234" });
    expect(parseUpiResult(response("Status=SUCCESS&txnId=%E0%A4%A"))).toEqual({ kind: "success", ref: "E0A4A" });       // broken encoding: kept as letters and digits
  });

  it("garbage is unknown and never throws", () => {
    const garbage: unknown[] = [42, "SUCCESS", [], { resultCode: "0" }, { resultCode: OK, extra: "Status=SUCCESS" }, { resultCode: OK, extra: 7 },
      { resultCode: OK, extra: { response: 12 } }, { resultCode: OK, extra: { response: { Status: "SUCCESS" } } }, { resultCode: OK, data: { Status: "SUCCESS" } },
      { resultCode: OK, extra: { response: "&&&===&=&" } }, { resultCode: OK, extra: { response: "no pairs here" } }, { resultCode: OK, extra: [["Status", "SUCCESS"]] }];
    for (const g of garbage) expect(parseUpiResult(g as never)).toEqual({ kind: "unknown" });
  });

  it("a hostile string cannot do anything but be cut down to letters and digits", () => {
    const hostile = "Status=SUCCESS&txnId=<script>alert(1)</script>';DROP TABLE orders;--&__proto__=x&constructor=y&toString=z";
    expect(parseUpiResult(response(hostile))).toEqual({ kind: "success", ref: "scriptalert1scriptDROPTABLEorders" });
    expect(({} as Record<string, unknown>).x).toBeUndefined();
    const long = parseUpiResult(response(`Status=SUCCESS&txnId=${"9".repeat(100_000)}`));
    expect(long).toEqual({ kind: "success", ref: "9".repeat(40) });
    // a status pushed past the cut by a very long value is not read at all
    expect(parseUpiResult(response(`txnId=${"A".repeat(10_000)}&Status=SUCCESS`))).toEqual({ kind: "unknown" });
    // an object that throws when looked at
    const trap = { resultCode: OK, get extra(): object { throw new Error("no"); } };
    expect(parseUpiResult(trap)).toEqual({ kind: "unknown" });
    const many = Object.fromEntries(Array.from({ length: 5000 }, (_, i) => [`k${i}`, "v"]));
    expect(parseUpiResult({ resultCode: OK, extra: { ...many, Status: "SUCCESS" } })).toEqual({ kind: "unknown" });       // only the first few keys are looked at
  });
});

describe("a reference", () => {
  it("keeps letters and digits, at most 40", () => {
    expect(cleanRef("AB-12 34/xy")).toBe("AB1234xy");
    expect(cleanRef("7".repeat(60))).toBe("7".repeat(40));
    expect(cleanRef(412345678901)).toBe("412345678901");
  });
  it("is nothing when it says nothing", () => {
    for (const v of ["", "   ", "null", "NULL", "undefined", "NA", "N/A", "none", "---", null, undefined, {}, [], true]) expect(cleanRef(v)).toBeNull();
  });
});
