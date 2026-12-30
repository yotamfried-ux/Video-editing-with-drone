import React from 'react';
import {
  Pressable, Text, ActivityIndicator,
  StyleSheet, ViewStyle, TextStyle,
} from 'react-native';
import { MaterialCommunityIcons } from '@expo/vector-icons';
import { Colors, Spacing, Radius } from '../constants/theme';
import { ui } from '../lib/ui';
import { Typography } from '../constants/typography';

type Variant = 'primary' | 'secondary' | 'ghost' | 'danger' | 'dangerText';

interface Props {
  label: string;
  onPress: () => void;
  variant?: Variant;
  loading?: boolean;
  disabled?: boolean;
  style?: ViewStyle;
  testID?: string;
  /** Shown before the label. */
  icon?: React.ComponentProps<typeof MaterialCommunityIcons>['name'];
}

const variantStyles: Record<Variant, { container: ViewStyle; text: TextStyle }> = {
  primary: {
    container: { backgroundColor: Colors.accent },
    text: { color: Colors.background },
  },
  secondary: {
    container: { backgroundColor: Colors.card, borderWidth: 1, borderColor: Colors.cardBorder },
    text: { color: Colors.textPrimary },
  },
  ghost: {
    container: { backgroundColor: 'transparent' },
    text: { color: Colors.accent },
  },
  danger: {
    container: { backgroundColor: Colors.danger },
    text: { color: Colors.textPrimary },
  },
  // A destructive action that should not be the loudest thing on the screen.
  dangerText: {
    container: { backgroundColor: 'transparent' },
    text: { color: Colors.danger },
  },
};

export function Button({ label, onPress, variant = 'primary', loading, disabled, style, testID, icon }: Props) {
  const vs = variantStyles[variant];
  return (
    <Pressable
      testID={testID}
      onPress={onPress}
      disabled={disabled || loading}
      accessibilityRole="button"
      accessibilityLabel={label}
      accessibilityState={{ disabled: Boolean(disabled || loading), busy: Boolean(loading) }}
      style={[styles.base, vs.container, disabled && !loading && styles.disabled, style]}
      {...ui('press', variant === 'primary' && 'on-accent', variant === 'primary' && 'glow')}
    >
      {/* The label stays while it works, so the button keeps its size and still says what is happening. */}
      {loading
        ? <ActivityIndicator size="small" color={vs.text.color as string} />
        : icon ? <MaterialCommunityIcons name={icon} size={20} color={vs.text.color as string} /> : null}
      <Text style={[styles.label, vs.text]}>{label}</Text>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  base: {
    minHeight: 52,
    paddingVertical: Spacing.sm,
    borderRadius: Radius.lg,
    flexDirection: 'row',
    gap: Spacing.sm,
    alignItems: 'center',
    justifyContent: 'center',
    paddingHorizontal: Spacing.lg,
  },
  label: {
    ...Typography.title,
    letterSpacing: 0.2,
    textAlign: 'center',
    flexShrink: 1,
  },
  disabled: { opacity: 0.45 },
});
