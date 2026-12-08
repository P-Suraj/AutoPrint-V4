// "Pay ₹X online", for a shop that takes payment online first (Razorpay). The order only reaches the shop once the
// payment has gone through, so until the server says so the screen stays on "Waiting for your payment".
// Coming back from the payment page is never taken as paid: the order is asked for again, and that answer decides.
import { useState } from "react";
import { Linking, StyleSheet, View } from "react-native";
import { useMutation } from "@tanstack/react-query";
import { api, errorMessage } from "../api";
import { isPayUrl, payByLine } from "../order/logic";
import { space } from "../theme";
import { Button, Card, FadeInUp, Note, Text, haptic } from "../ui";

export function OnlinePayCard({ orderId, secret, amount, payBy, refresh }: {
  orderId: string; secret: string; amount: string | null; payBy: string | null | undefined; refresh: () => Promise<unknown>;
}) {
  const [opened, setOpened] = useState(false);
  const [failed, setFailed] = useState<string | null>(null);
  const pay = useMutation({
    mutationFn: async () => {
      const r = await api.payOrder(orderId, secret);
      if (!isPayUrl(r.checkout_url)) throw new Error("bad link");
      await Linking.openURL(r.checkout_url);
    },
    onSuccess: () => { setOpened(true); setFailed(null); },
    onError: (e) => setFailed(e instanceof Error && e.message === "bad link" ? "Could not open the payment page. Please try again." : errorMessage(e)),
    onSettled: () => void refresh(),                // whatever happened, ask what the server says now
  });
  const line = payByLine(payBy);
  return (
    <FadeInUp>
      <Card testID="online-pay-card">
        <View style={styles.words}>
          <Text strong>Pay online to send this to the shop</Text>
          <Text variant="meta">The shop sees your print only after you pay.</Text>
          {line ? <Text variant="meta">{line}</Text> : null}
        </View>
        <Button variant="primary" size="lg" fullWidth icon="credit-card" label={amount ? `Pay ${amount} online` : "Pay online"}
          loading={pay.isPending} onPress={() => { haptic("light"); setFailed(null); pay.mutate(); }} />
        {failed ? <Note tone="error">{failed}</Note> : null}
        {opened && !failed ? (
          <FadeInUp key="opened">
            <Note title="Finished paying?">This screen updates by itself once the payment reaches AutoPrint. It can take a moment.</Note>
          </FadeInUp>
        ) : null}
      </Card>
    </FadeInUp>
  );
}

const styles = StyleSheet.create({ words: { gap: 2 } });
