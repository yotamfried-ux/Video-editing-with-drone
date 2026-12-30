import React from 'react';
import { StyleProp, View, ViewStyle } from 'react-native';
import { ui } from '../lib/ui';
import { Colors, Radius } from '../constants/theme';

/** A placeholder in the shape of the content that is loading. Light passes over it; with "reduce motion" on it stays still. */
export function Skeleton({ style }: { style?: StyleProp<ViewStyle> }) {
  return <View aria-hidden style={[{ backgroundColor: Colors.card, borderRadius: Radius.md }, style]} {...ui('skeleton')} />;
}
