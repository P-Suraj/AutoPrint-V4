// The order: pay, the live status of each file, the code to say at the counter, cancel.
// It shows what the server says and nothing more; the words of each file are the server's own, so the screen
// can never say more than is known ("Sent to printer", never "Printed"). The rules are in src/order/logic.ts
// and src/pay/; the website's order page (apps/web/src/pages/OrderPage.tsx) is the model.
import { useEffect, useRef, useState, type ReactNode } from "react";
import { View, StyleSheet } from "react-native";
import { router, useLocalSearchParams } from "expo-router";
import { useMutation } from "@tanstack/react-query";
import { api, errorMessage } from "../../src/api";
import { forgetOrder, savedOrders } from "../../src/store";
import { space, useTheme } from "../../src/theme";
import { Button, Card, FadeInUp, Note, Screen, Skeleton, Text, TopBar, haptic } from "../../src/ui";
import { JobCard } from "../../src/order/JobCard";
import { Ticket } from "../../src/order/Ticket";
import { approvalLine, cancelQuestion, facts, progress, refundLine, refundNote } from "../../src/order/logic";
import { orderSecret } from "../../src/order/secret";
import { useOrder } from "../../src/order/useOrder";
import { PayCard } from "../../src/pay/PayCard";
import { payBox } from "../../src/pay/payBox";
import { usePayment } from "../../src/pay/usePayment";

const CLOCK_MS = 15_000;               // how often "Pay within 14 min" is counted again

/** The time now, counted again every 15 seconds while `running`. */
function useNow(running: boolean): number {
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    if (!running) return;
    setNow(Date.now());
    const t = setInterval(() => setNow(Date.now()), CLOCK_MS);
    return () => clearInterval(t);
  }, [running]);
  return now;
}

function NotAvailable({ children }: { children: ReactNode }) {
  return (
    <Screen topBar={<TopBar back title="Your order" />}>
      <Card>
        <Text variant="heading">Order not available</Text>
        {children}
        <Button variant="primary" fullWidth label="Start a new order" onPress={() => router.replace("/")} />
      </Card>
    </Screen>
  );
}

export default function Order() {
  const { colors: c } = useTheme();
  const params = useLocalSearchParams<{ orderId: string; from?: string }>();
  const orderId = typeof params.orderId === "string" ? params.orderId : "";

  // undefined: still reading the keystore. null: this phone does not hold the order's secret.
  const [secret, setSecret] = useState<string | null | undefined>(undefined);
  useEffect(() => {
    let on = true;
    void orderSecret(orderId).then((s) => { if (on) setSecret(s); });
    return () => { on = false; };
  }, [orderId]);

  // The pay page's "Back to my order" opens this screen with ?from=payment. That proves nothing: it only tells the
  // screen to have the server check. The mark is then taken away, so coming back to the screen does not start it again.
  const [cameBack] = useState(() => params.from === "payment");
  useEffect(() => {
    if (params.from === "payment") router.setParams({ from: undefined });
  }, [params.from]);

  const { order, gone, stale, refresh } = useOrder(orderId, secret);
  const payment = usePayment({ orderId, secret, order, refresh, cameBack });
  const now = useNow(!!order?.pay_by);

  // the server no longer has it, so there is nothing to go back to
  const lost = gone?.code === "order_not_found";
  useEffect(() => { if (lost) void forgetOrder(orderId); }, [lost, orderId]);

  // "Print another file" goes back to the shop this order was sent to, when the phone still knows which
  const [shopCode, setShopCode] = useState<string | null>(null);
  useEffect(() => {
    let on = true;
    void savedOrders().then((all) => { if (on) setShopCode(all.find((o) => o.id === orderId)?.shopCode ?? null); });
    return () => { on = false; };
  }, [orderId]);

  // A step that completes while the customer watches: one light tick. Everything sent to the printer: the one
  // celebrated moment. Nothing on opening an order that was already there.
  const steps = order ? progress(order) : null;
  const allDone = !!order && facts(order).allDone;
  const before = useRef<number | null>(null);
  useEffect(() => {
    if (steps === null) return;
    if (before.current !== null && steps > before.current) haptic(allDone ? "success" : "light");
    before.current = steps;
  }, [steps, allDone]);

  const [asking, setAsking] = useState(false);       // "Cancel this print request?" is on the screen
  const cancel = useMutation({
    mutationFn: () => api.cancelOrder(orderId, secret as string),
    onSettled: async () => { setAsking(false); await refresh(); },     // either way, show what the server says now
  });

  if (secret === null) {
    return <NotAvailable><Text>This order can only be opened on the phone where it was started.</Text></NotAvailable>;
  }
  if (gone) return <NotAvailable><Note tone="error">{gone.message}</Note></NotAvailable>;
  if (!order) {
    return (
      <Screen topBar={<TopBar back title="Your order" />}>
        {stale ? <Note tone="error">Could not reach AutoPrint. Check your connection; this screen keeps trying by itself.</Note> : null}
        <View accessible accessibilityLabel="Loading your order" style={styles.stack}>
          <Skeleton height={132} radius={16} />
          <Skeleton height={148} radius={16} />
        </View>
      </Screen>
    );
  }

  const f = facts(order);
  const box = payBox(order, payment, now);
  const refund = refundLine(order);
  const approval = approvalLine(order);
  const home = () => router.replace(shopCode ? `/s/${shopCode}` : "/");

  return (
    <Screen topBar={<TopBar back title="Your order" />}>
      <Ticket shopName={order.shop_name} code={order.short_code} done={f.allDone} sayCode={f.sayCode} payAtCounter={f.payAtCounter} paidLine={f.paidLine} />
      {stale ? <Note tone="warn">Updates are delayed. Check your connection; this screen keeps trying by itself.</Note> : null}
      {order.jobs.length === 0 ? <Note>This order has not been sent to the shop yet.</Note> : null}
      <PayCard box={box} error={payment.error} onPay={payment.pay} onTell={payment.tell} onNotPaid={payment.notPaid} />
      {order.jobs.map((j) => (
        <JobCard key={j.job_id} status={j.status} message={j.customer_message} name={j.document_name} refund={refundNote(order, j)} />
      ))}
      {refund ? <Note tone={refund.tone}>{refund.text}</Note> : null}

      {approval || f.live ? (
        <View style={styles.foot}>
          {approval ? <Text variant="meta">{approval}</Text> : null}
          {f.live ? (
            <View style={styles.live}>
              <View style={[styles.dot, { backgroundColor: c.ok }]} />
              <Text variant="meta" style={styles.fill}>This screen updates by itself. You can keep it open.</Text>
            </View>
          ) : null}
        </View>
      ) : null}

      {cancel.isError ? <Note tone="error">{errorMessage(cancel.error)}</Note> : null}
      {order.can_cancel && !asking ? (
        <Button variant="danger" label="Cancel this print" onPress={() => { cancel.reset(); setAsking(true); }} />
      ) : null}
      {order.can_cancel && asking ? (
        <FadeInUp>
          <Card>
            <Text accessibilityRole="alert">{cancelQuestion(order)}</Text>
            <View style={styles.choices}>
              <Button variant="danger" label="Yes, cancel" loading={cancel.isPending} onPress={() => cancel.mutate()} />
              <Button label="Keep it" disabled={cancel.isPending} onPress={() => setAsking(false)} />
            </View>
          </Card>
        </FadeInUp>
      ) : null}
      {!f.live ? <Button variant={f.calledOff ? "primary" : "quiet"} fullWidth icon="file-plus" label="Print another file" onPress={home} /> : null}
    </Screen>
  );
}

const styles = StyleSheet.create({
  stack: { gap: space.lg },
  foot: { gap: space.sm },
  live: { flexDirection: "row", alignItems: "flex-start", gap: space.sm },
  dot: { width: 8, height: 8, borderRadius: 4, marginTop: 6 },      // level with the first line of the text beside it
  fill: { flex: 1 },
  choices: { flexDirection: "row", flexWrap: "wrap", gap: space.sm },
});
