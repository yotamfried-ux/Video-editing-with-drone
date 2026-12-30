import React from 'react';
import { StyleSheet, View } from 'react-native';
import { MaterialCommunityIcons } from '@expo/vector-icons';
import { Text } from './Text';
import { ui } from '../lib/ui';
import { Colors, Radius, Spacing } from '../constants/theme';

const TONES = {
  error: { icon: 'alert-circle-outline', color: Colors.danger, bg: 'rgba(239,68,68,0.12)' },
  ok: { icon: 'check-circle-outline', color: Colors.success, bg: 'rgba(34,197,94,0.12)' },
} as const;

/** The result of what the person just did, next to it: an icon and words, never colour alone. */
export function Banner({ tone, children, testID }: { tone: keyof typeof TONES; children: string; testID?: string }) {
  const t = TONES[tone];
  return (
    <View role={tone === 'error' ? 'alert' : 'status'} style={[styles.banner, { backgroundColor: t.bg, borderColor: t.color }]} {...ui(tone === 'error' ? 'shake' : 'fade')}>
      <MaterialCommunityIcons name={t.icon} size={20} color={t.color} />
      <View style={styles.text}><Text testID={testID} variant="body">{children}</Text></View>
    </View>
  );
}

const styles = StyleSheet.create({
  banner: { flexDirection: 'row', gap: Spacing.sm, padding: Spacing.md, borderRadius: Radius.md, borderWidth: 1 },
  text: { flex: 1 },
});
