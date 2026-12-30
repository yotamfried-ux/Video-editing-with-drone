import React from 'react';
import { ScrollView, StyleSheet, View } from 'react-native';
import { SafeArea } from '@/shared/components/SafeArea';
import { ScreenHeader } from '@/shared/components/ScreenHeader';
import { Text } from '@/shared/components/Text';
import { ui } from '@/shared/lib/ui';
import { Colors, Spacing } from '@/shared/constants/theme';

interface Props {
  title: string;
  subtitle?: React.ReactNode;
  onBack: () => void;
  /** Above the title: the steps, or an icon. */
  top?: React.ReactNode;
  children: React.ReactNode;
}

/** The frame of every sign-in screen: centred when there is room, and scrolling when there is not (a phone on its side, or an open keyboard). */
export function AuthScreen({ title, subtitle, onBack, top, children }: Props) {
  return (
    <SafeArea width="form">
      <View style={styles.sky} pointerEvents="none"><View style={styles.glow} /></View>
      <ScreenHeader backTestID="auth-back" onBack={onBack} />
      <ScrollView contentContainerStyle={styles.scroll} keyboardShouldPersistTaps="handled">
        {/* The key replays the arrival when the step changes. */}
        <View key={title} style={styles.body} {...ui('enter')}>
          {top}
          <Text variant="display" style={styles.center}>{title}</Text>
          {subtitle ? <Text variant="body" color={Colors.textSecondary} style={styles.center}>{subtitle}</Text> : null}
          <View style={styles.form}>{children}</View>
        </View>
      </ScrollView>
    </SafeArea>
  );
}

const styles = StyleSheet.create({
  scroll: { flexGrow: 1, justifyContent: 'center', paddingHorizontal: Spacing.lg, paddingBottom: Spacing.xl },
  body: { gap: Spacing.sm },
  form: { gap: Spacing.sm, marginTop: Spacing.lg },
  center: { textAlign: 'center' },
  // As wide as the window, not as the form, and it cuts the glow so that the page never scrolls sideways.
  sky: { position: 'fixed' as unknown as 'absolute', top: 0, right: 0, bottom: 0, left: 0, overflow: 'hidden' },
  glow: {
    position: 'absolute', top: -260, right: -200, width: 560, height: 560,
    ...({ backgroundImage: 'radial-gradient(closest-side, rgba(0,229,255,0.12), transparent)' } as object),
  },
});
