import React from 'react';
import { StyleSheet, View, ViewStyle } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { Colors, ContentWidth } from '../constants/theme';

interface Props {
  children: React.ReactNode;
  style?: ViewStyle;
  /** Widest the content may grow on a tablet or desktop. Phones are narrower than every value. */
  width?: keyof typeof ContentWidth;
}

export function SafeArea({ children, style, width }: Props) {
  return (
    <SafeAreaView style={[styles.root, style]}>
      {width ? <View style={[styles.content, { maxWidth: ContentWidth[width] }]}>{children}</View> : children}
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: Colors.background },
  content: { flex: 1, width: '100%', alignSelf: 'center' },
});
