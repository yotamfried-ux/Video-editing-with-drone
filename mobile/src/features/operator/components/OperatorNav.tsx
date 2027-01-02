import React, { useEffect } from 'react';
import { View, StyleSheet, ScrollView, Pressable } from 'react-native';
import { useRouter, usePathname } from 'expo-router';
import { Text } from '@/shared/components/Text';
import { UploadBanner } from './UploadBanner';
import { useOperatorUnlock } from '@/features/operator/hooks/useOperatorUnlock';
import { ui } from '@/shared/lib/ui';
import { Colors, Spacing, Radius } from '@/shared/constants/theme';

const TABS = [
  { id: 'pipeline', label: 'Pipeline', path: '/(operator)/pipeline' },
  { id: 'review', label: 'Review', path: '/(operator)/review' },
  { id: 'analytics', label: 'Analytics', path: '/(operator)/analytics' },
  { id: 'pricing', label: 'Pricing', path: '/(operator)/pricing' },
  { id: 'reels', label: 'Reels', path: '/(operator)/reels' },
  { id: 'athletes', label: 'Athletes', path: '/(operator)/athletes' },
  { id: 'support', label: 'Support', path: '/(operator)/support' },
  { id: 'settings', label: 'Settings', path: '/(operator)/settings' },
] as const;

export function OperatorNav() {
  const router = useRouter();
  const pathname = usePathname();
  const current = pathname.split('/').pop();

  // Every screen has its own copy of this menu, which starts at its beginning: on a phone the chosen entry could be out of sight.
  useEffect(() => {
    document.querySelectorAll(`[data-testid="operator-nav-${current}"]`).forEach((el) => el.scrollIntoView({ inline: 'center', block: 'nearest' }));
  }, [current]);

  return (
    <View style={styles.wrap}>
      <View style={styles.header}>
        <Text variant="caption" color={Colors.accent}>OPERATOR · SPORTREEL</Text>
        <Pressable
          style={styles.exit}
          {...ui('press')}
          accessibilityRole="button"
          accessibilityLabel="Exit operator mode"
          onPress={() => {
            // Re-lock so the next entry requires biometric again.
            useOperatorUnlock.getState().lock();
            router.replace('/(tabs)/discover');
          }}
        >
          <Text variant="caption" color={Colors.textSecondary}>Exit ✕</Text>
        </Pressable>
      </View>
      <ScrollView testID="operator-nav-scroll" horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={styles.tabs}>
        {TABS.map((t) => {
          const active = current === t.path.split('/').pop();
          return (
            <Pressable
              key={t.path}
              testID={`operator-nav-${t.id}`}
              onPress={() => router.replace(t.path as never)}
              style={[styles.tab, active && styles.tabActive]}
              accessibilityRole="tab"
              {...ui('press', active && 'on-accent')}
              accessibilityState={{ selected: active }}
            >
              <Text variant="caption" color={active ? Colors.background : Colors.textSecondary}>
                {t.label}
              </Text>
            </Pressable>
          );
        })}
      </ScrollView>
      <UploadBanner />
    </View>
  );
}

const styles = StyleSheet.create({
  wrap: { gap: Spacing.sm, paddingBottom: Spacing.sm },
  header: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' },
  tabs: { gap: Spacing.xs, paddingVertical: Spacing.xs },
  exit: { minHeight: 44, justifyContent: 'center', paddingHorizontal: Spacing.sm, marginRight: -Spacing.sm, borderRadius: Radius.md },
  tab: {
    justifyContent: 'center',
    minHeight: 44,
    paddingHorizontal: Spacing.md,
    paddingVertical: Spacing.sm,
    borderRadius: Radius.full,
    backgroundColor: Colors.card,
  },
  tabActive: { backgroundColor: Colors.accent },
});
