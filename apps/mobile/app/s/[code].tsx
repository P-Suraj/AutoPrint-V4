// PLACEHOLDER. Shop: prices, choose files, settings, price, send. Replace this whole file.
import { useLocalSearchParams } from "expo-router";
import { normalizeShopCode } from "../../src/shared/shopCode";
import { Card, Note, Screen, Text, TopBar } from "../../src/ui";

export default function Shop() {
  const { code: raw } = useLocalSearchParams<{ code: string }>();
  const { code, valid } = normalizeShopCode(raw ?? "");
  return (
    <Screen topBar={<TopBar back title="Shop" />}>
      <Card>
        <Text variant="eyebrow">Shop code</Text>
        <Text variant="code">{code}</Text>
        <Text>The shop's prices, the file picker, the print settings and the Send button will be here.</Text>
      </Card>
      {valid ? null : <Note tone="warn">This is not a shop code. A code is three letters and three digits.</Note>}
    </Screen>
  );
}
