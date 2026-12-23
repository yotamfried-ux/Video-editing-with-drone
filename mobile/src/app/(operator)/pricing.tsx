import React, { useState } from 'react';
import { View, StyleSheet, ScrollView, TextInput } from 'react-native';
import { SafeArea } from '@/shared/components/SafeArea';
import { Text } from '@/shared/components/Text';
import { Card } from '@/shared/components/Card';
import { Button } from '@/shared/components/Button';
import { Spacer } from '@/shared/components/Spacer';
import { OperatorNav } from '@/features/operator/components/OperatorNav';
import { usePricing } from '@/features/operator/hooks/usePricing';
import { Colors, Spacing } from '@/shared/constants/theme';

/** Lowest amount the payment page accepts, in agorot. */
const MIN_AGOROT = 200;

function toAgorot(shekels: string): number | null {
  const clean = shekels.trim().replace(',', '.');
  if (!/^\d{1,5}(\.\d{1,2})?$/.test(clean)) return null;
  const agorot = Math.round(Number(clean) * 100);
  return agorot >= MIN_AGOROT ? agorot : null;
}

function PriceRow({
  sport,
  priceIls,
  saving,
  onSave,
}: {
  sport: string;
  priceIls: number;
  saving: boolean;
  onSave: (shekels: number) => void;
}) {
  // Shown in shekels, stored in agorot.
  const [value, setValue] = useState(String(priceIls / 100));
  const agorot = toAgorot(value);

  return (
    <Card bordered style={styles.row}>
      <View style={{ flex: 1 }}>
        <Text variant="title" style={{ textTransform: 'capitalize' }}>{sport}</Text>
        {sport === 'default' && (
          <Text variant="caption" color={Colors.textSecondary}>
            Fallback for unlisted sports
          </Text>
        )}
      </View>
      <View style={styles.priceInputWrap}>
        <Text variant="title" color={Colors.textSecondary}>₪</Text>
        <TextInput
          value={value}
          onChangeText={setValue}
          keyboardType="decimal-pad"
          testID={`pricing-input-${sport}`}
          accessibilityLabel={`Price for ${sport} in shekels`}
          style={[styles.priceInput, agorot === null && styles.invalid]}
          placeholderTextColor={Colors.textSecondary}
        />
      </View>
      <Button
        label="Save"
        testID={`pricing-save-${sport}`}
        disabled={agorot === null || agorot === priceIls}
        onPress={() => { if (agorot !== null) onSave(agorot); }}
        loading={saving}
        variant="secondary"
        style={{ minHeight: 44, paddingHorizontal: Spacing.md }}
      />
    </Card>
  );
}

export default function PricingScreen() {
  const { rows, saving, error, updatePrice, addSport } = usePricing();
  const [newSport, setNewSport] = useState('');
  const [newPrice, setNewPrice] = useState('');
  return (
    <SafeArea width="operator">
      <View style={styles.container}>
        <OperatorNav />
        <ScrollView contentContainerStyle={{ gap: Spacing.md, paddingBottom: Spacing.xl }}>
          <Text variant="display">Pricing</Text>
          <Text variant="caption" color={Colors.textSecondary}>
            One-time price per sport, in shekels (₪). The lowest price is ₪2.
          </Text>

          {error && (
            <Text variant="caption" color={Colors.danger}>{error}</Text>
          )}

          {rows
            .slice()
            .sort((a, b) => (a.sport === 'default' ? 1 : b.sport === 'default' ? -1 : a.sport.localeCompare(b.sport)))
            .map((r) => (
              <PriceRow
                key={r.sport}
                sport={r.sport}
                priceIls={r.price_ils}
                saving={saving === r.sport}
                onSave={(agorot) => updatePrice(r.sport, agorot)}
              />
            ))}

          <Spacer size={Spacing.md} />
          <Card bordered style={{ gap: Spacing.sm }}>
            <Text variant="title">Add a Sport</Text>
            <TextInput
              value={newSport}
              onChangeText={setNewSport}
              placeholder="Sport name (e.g. skateboarding)"
              placeholderTextColor={Colors.textSecondary}
              autoCapitalize="none"
              style={styles.addInput}
            />
            <TextInput
              value={newPrice}
              onChangeText={setNewPrice}
              placeholder="Price in ₪"
              placeholderTextColor={Colors.textSecondary}
              keyboardType="decimal-pad"
              accessibilityLabel="Price in shekels"
              style={styles.addInput}
            />
            <Button
              label="Add Sport"
              testID="pricing-add"
              disabled={!newSport.trim() || toAgorot(newPrice) === null}
              onPress={() => {
                const agorot = toAgorot(newPrice);
                if (newSport.trim() && agorot !== null) {
                  addSport(newSport.trim().toLowerCase(), agorot);
                  setNewSport('');
                  setNewPrice('');
                }
              }}
            />
          </Card>
        </ScrollView>
      </View>
    </SafeArea>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1, padding: Spacing.lg },
  row: { flexDirection: 'row', alignItems: 'center', gap: Spacing.sm },
  priceInputWrap: { flexDirection: 'row', alignItems: 'center', gap: Spacing.sm },
  priceInput: {
    color: Colors.textPrimary,
    fontSize: 18,
    fontWeight: '700',
    width: 88,
    textAlign: 'right',
    padding: Spacing.sm,
    borderWidth: 1,
    borderColor: Colors.cardBorder,
    borderRadius: 8,
    backgroundColor: Colors.background,
  },
  invalid: { borderColor: Colors.danger },
  addInput: {
    backgroundColor: Colors.background,
    color: Colors.textPrimary,
    borderRadius: 12,
    padding: Spacing.md,
    borderWidth: 1,
    borderColor: Colors.cardBorder,
    fontSize: 15,
  },
});
