import React from 'react';
import { View, Text, StyleSheet } from 'react-native';
import { Colors, Radius, Spacing } from '../constants/theme';

type BadgeType = 'live' | 'sold' | 'expired';

interface Props {
  type: BadgeType;
  expiresAt?: string;
}

function formatCountdown(expiresAt: string): string {
  const diff = new Date(expiresAt).getTime() - Date.now();
  if (diff <= 0) return 'Expired';
  const h = Math.floor(diff / 3600000);
  const m = Math.floor((diff % 3600000) / 60000);
  // Days for a clip that is on sale for days; hours and minutes only when the end is near.
  const days = Math.floor(h / 24);
  if (days >= 1) return `${days} day${days === 1 ? '' : 's'} left`;
  return h > 0 ? `${h}h ${m}m left` : `${m}m left`;
}

export function Badge({ type, expiresAt }: Props) {
  const endingSoon = Boolean(expiresAt) && new Date(expiresAt as string).getTime() - Date.now() < 24 * 3600000;
  const configs = {
    live:    { bg: endingSoon ? Colors.danger : 'rgba(10,14,26,0.78)', text: expiresAt ? formatCountdown(expiresAt) : 'LIVE', label: '' },
    sold:    { bg: Colors.cardBorder, text: 'Sold', label: '' },
    expired: { bg: Colors.card,     text: 'Expired',   label: '' },
  };
  const cfg = configs[type];
  return (
    <View style={[styles.badge, { backgroundColor: cfg.bg }]}>
      <Text style={styles.text}>{cfg.label}{cfg.text}</Text>
    </View>
  );
}

const styles = StyleSheet.create({
  badge: {
    paddingHorizontal: Spacing.sm,
    paddingVertical: 3,
    borderRadius: Radius.full,
  },
  text: { color: '#fff', fontSize: 11, fontWeight: '600' },
});
