type Behaviour =
  | 'press' | 'on-accent' | 'glow' | 'link' | 'clip'
  | 'enter' | 'stagger' | 'pop' | 'fade' | 'shake' | 'state' | 'skeleton'
  | 'backdrop' | 'dialog' | 'dialog-actions';

/** Asks for touch, hover and motion behaviour. The rules are in `mobile/public/index.html`, which also honours "reduce motion". */
export function ui(...behaviours: (Behaviour | false | null | undefined)[]): object {
  // react-native-web turns `dataSet` into data-* attributes; React Native's own types do not know it.
  return { dataSet: { ui: behaviours.filter(Boolean).join(' ') } };
}
