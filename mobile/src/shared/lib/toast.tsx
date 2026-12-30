import React, { useEffect, useState } from 'react';
import { Pressable, StyleSheet, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { MaterialCommunityIcons } from '@expo/vector-icons';
import { create } from 'zustand';
import { Text } from '@/shared/components/Text';
import { ui } from '@/shared/lib/ui';
import { Colors, Radius, Spacing } from '@/shared/constants/theme';

const VISIBLE_MS = 5000;

const useToast = create<{ toast: { id: number; text: string } | null }>(() => ({ toast: null }));
let nextId = 1;

/** Says that something was done, without stopping the person. A failure or a question belongs in `showAlert`. */
export function showToast(text: string): void {
  useToast.setState({ toast: { id: nextId++, text } });
}

export function ToastHost(): React.ReactElement {
  const toast = useToast((s) => s.toast);
  const insets = useSafeAreaInsets();
  const [held, setHeld] = useState(false);

  useEffect(() => {
    if (!toast || held) return;
    const timer = setTimeout(() => useToast.setState({ toast: null }), VISIBLE_MS);
    return () => clearTimeout(timer);
  }, [toast, held]);
  const close = () => { setHeld(false); useToast.setState({ toast: null }); };

  return (
    // The region is always there: a screen reader announces only what changes inside one it already knows.
    <View role="status" aria-live="polite" pointerEvents="box-none" style={[styles.region, { bottom: insets.bottom + 84 }]}>
      {toast ? (
        <View key={toast.id} testID="toast" style={styles.bar} onPointerEnter={() => setHeld(true)} onPointerLeave={() => setHeld(false)} {...ui('enter')}>
          <MaterialCommunityIcons name="check-circle" size={20} color={Colors.success} />
          <View style={styles.text}><Text variant="body">{toast.text}</Text></View>
          <Pressable onPress={close} style={styles.close} accessibilityRole="button" accessibilityLabel="Close message" {...ui('press')}>
            <MaterialCommunityIcons name="close" size={18} color={Colors.textSecondary} />
          </Pressable>
        </View>
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  region: { position: 'fixed' as unknown as 'absolute', left: 12, right: 12, zIndex: 9999, alignItems: 'center' },
  bar: {
    flexDirection: 'row', alignItems: 'center', gap: Spacing.sm, width: '100%', maxWidth: 480,
    paddingLeft: Spacing.md, paddingRight: Spacing.xs, paddingVertical: Spacing.xs,
    backgroundColor: Colors.card, borderWidth: 1, borderColor: Colors.cardBorder, borderRadius: Radius.lg,
    boxShadow: '0 16px 40px -12px rgba(0,0,0,0.7)',
  },
  text: { flex: 1 },
  close: { width: 44, height: 44, borderRadius: 22, alignItems: 'center', justifyContent: 'center' },
});
