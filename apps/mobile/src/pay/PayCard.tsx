// "Pay ₹X by UPI", the optional pay link of a sent order (H-33, the website's /pay page in app form).
// The server says whether the shop offers it; the button opens the phone's UPI app with the shop's UPI ID, the
// amount and the pickup code as the note. Paying here is optional and AutoPrint records nothing: the shopkeeper
// sees the money in their own UPI app. So the app never says "paid"; it only says where the money went.
import { useState } from "react";
import { Linking, StyleSheet, View } from "react-native";
import { useQuery } from "@tanstack/react-query";
import { api } from "../api";
import { radius, space, useTheme } from "../theme";
import { Button, Card, FadeInUp, Icon, Note, Text, formatMoney, haptic } from "../ui";

/** Only a upi://pay address is ever handed to the phone. */
export const isUpiPay = (uri: string | null | undefined): uri is string => !!uri && /^upi:\/\/pay\?/i.test(uri);

/** Asks the server once while the order is open (and again after a minute): the shop can switch the link off. */
export function usePayLink(orderId: string, enabled: boolean) {
  return useQuery({
    queryKey: ["pay", orderId],
    queryFn: () => api.payInfo(orderId),
    enabled: enabled && !!orderId,
    staleTime: 60_000,
    retry: 1,
  });
}

export function PayCard({ orderId, enabled }: { orderId: string; enabled: boolean }) {
  const { colors: c } = useTheme();
  const q = usePayLink(orderId, enabled);
  const [opened, setOpened] = useState(false);
  const [noApp, setNoApp] = useState(false);
  const info = q.data;
  if (!enabled || !info?.open || !isUpiPay(info.upi_uri) || info.total_paise == null || !info.upi_id) return null;

  const pay = async () => {
    haptic("light");
    try {
      await Linking.openURL(info.upi_uri as string);
      setOpened(true);
      setNoApp(false);
    } catch {
      setNoApp(true);
    }
  };

  return (
    <FadeInUp>
      <Card testID="pay-card">
        <View style={styles.head}>
          <View style={[styles.badge, { backgroundColor: c.brandSoft }]}><Icon name="zap" size={18} tone="brand" /></View>
          <View style={styles.fill}>
            <Text strong>Pay now by UPI</Text>
            <Text variant="meta">Optional. You can also pay at the counter.</Text>
          </View>
        </View>
        <Button variant="primary" size="lg" fullWidth icon="smartphone" label={`Pay ${formatMoney(info.total_paise)} with UPI`} accessibilityLabel={`Pay ${formatMoney(info.total_paise).replace("₹", "")} rupees to ${info.shop_name} with a UPI app`} onPress={() => void pay()} />
        {opened ? (
          <FadeInUp key="opened">
            <Note title="Paid in your UPI app?">The shop sees it in their own UPI app. Show your order code when you collect.</Note>
          </FadeInUp>
        ) : null}
        {noApp ? (
          <FadeInUp key="noapp">
            <Note tone="warn" title="No UPI app opened">
              Pay {formatMoney(info.total_paise)} to the UPI ID below from any UPI app, or pay at the counter.
            </Note>
          </FadeInUp>
        ) : null}
        <View style={styles.idRow} accessible accessibilityLabel={`UPI ID ${info.upi_id}`}>
          <Text variant="meta">UPI ID</Text>
          <Text variant="meta" tone="ink" strong selectable numberOfLines={1} style={styles.id}>{info.upi_id}</Text>
        </View>
        <View style={styles.trust}>
          <Icon name="shield" size={14} tone="muted" />
          <Text variant="meta" style={styles.fill}>The money goes straight to the shop. AutoPrint never sees it.</Text>
        </View>
      </Card>
    </FadeInUp>
  );
}

const formatRupees = (paise: number) => `₹${paise % 100 === 0 ? paise / 100 : (paise / 100).toFixed(2)}`;

const styles = StyleSheet.create({
  head: { flexDirection: "row", alignItems: "center", gap: space.md },
  badge: { width: 40, height: 40, borderRadius: radius.control, alignItems: "center", justifyContent: "center" },
  fill: { flex: 1 },
  idRow: { flexDirection: "row", justifyContent: "space-between", gap: space.md },
  id: { flexShrink: 1 },
  trust: { flexDirection: "row", alignItems: "center", gap: space.sm },
});
