import React, { useEffect, useRef, useState } from 'react';
import { Pressable, StyleSheet, View } from 'react-native';
import { Text } from '@/shared/components/Text';
import { ui } from '@/shared/lib/ui';
import { Colors, Radius, Spacing } from '@/shared/constants/theme';

export interface DialogButton {
  text?: string;
  style?: 'default' | 'cancel' | 'destructive';
  onPress?: () => void;
}

interface QueuedDialog {
  title: string;
  message?: string;
  buttons: DialogButton[];
}

type Listener = (queue: QueuedDialog[]) => void;

let queue: QueuedDialog[] = [];
const listeners = new Set<Listener>();

function emit(): void {
  const snapshot = [...queue];
  listeners.forEach((l) => l(snapshot));
}

export function showAlert(title: string, message?: string, buttons?: DialogButton[]): void {
  const resolvedButtons: DialogButton[] =
    buttons && buttons.length > 0 ? buttons : [{ text: 'OK' }];
  queue = [...queue, { title, message, buttons: resolvedButtons }];
  emit();
}

function dismissAndRun(btn: DialogButton): void {
  queue = queue.slice(1);
  emit();
  btn.onPress?.();
}

export function ConfirmDialogHost(): React.ReactElement | null {
  const [items, setItems] = useState<QueuedDialog[]>(queue);

  useEffect(() => {
    const listener: Listener = (next) => setItems(next);
    listeners.add(listener);
    return () => {
      listeners.delete(listener);
    };
  }, []);

  const active = items[0];
  const box = useRef<View>(null);

  // The keyboard stays inside the dialog, Escape answers "no", and focus returns to where it was.
  useEffect(() => {
    if (!active) return;
    const before = document.activeElement as HTMLElement | null;
    const root = box.current as unknown as HTMLElement | null;
    root?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        const no = active.buttons.find((b) => b.style === 'cancel') ?? (active.buttons.length === 1 ? active.buttons[0] : null);
        if (no) dismissAndRun(no);
        return;
      }
      if (e.key !== 'Tab' || !root) return;
      const stops = Array.from(root.querySelectorAll<HTMLElement>('button, [tabindex="0"]'));
      const edge = e.shiftKey ? stops[0] : stops[stops.length - 1];
      const at = document.activeElement;
      if (at === edge || at === root || !root.contains(at)) {
        e.preventDefault();
        (e.shiftKey ? stops[stops.length - 1] : stops[0])?.focus();
      }
    };
    window.addEventListener('keydown', onKey);
    return () => {
      window.removeEventListener('keydown', onKey);
      before?.focus?.();
    };
  }, [active]);

  if (!active) return null;

  return (
    <View style={styles.backdrop} testID="confirm-dialog-host" {...ui('backdrop', 'fade')}>
      <View ref={box} role="alertdialog" aria-modal aria-label={active.title} tabIndex={-1} style={styles.dialog} {...ui('dialog')}>
        <Text variant="title">{active.title}</Text>
        {active.message ? (
          <Text variant="body" color={Colors.textSecondary} style={styles.message}>
            {active.message}
          </Text>
        ) : null}
        <View style={styles.actions} {...ui('dialog-actions')}>
          {active.buttons.map((btn, idx) => {
            const destructive = btn.style === 'destructive';
            const cancel = btn.style === 'cancel';
            return (
              <Pressable
                key={`${btn.text ?? 'btn'}-${idx}`}
                style={[
                  styles.button,
                  destructive && styles.destructiveButton,
                  cancel && styles.cancelButton,
                ]}
                onPress={() => dismissAndRun(btn)}
                accessibilityRole="button"
                {...ui('press')}
              >
                <Text
                  variant="body"
                  color={destructive ? Colors.danger : cancel ? Colors.textSecondary : Colors.accent}
                >
                  {btn.text ?? 'OK'}
                </Text>
              </Pressable>
            );
          })}
        </View>
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  backdrop: {
    position: 'fixed' as unknown as 'absolute',
    top: 0,
    left: 0,
    right: 0,
    bottom: 0,
    zIndex: 99999,
    backgroundColor: 'rgba(0,0,0,0.72)',
    alignItems: 'center',
    justifyContent: 'center',
    padding: Spacing.lg,
  },
  dialog: {
    width: '100%',
    maxWidth: 420,
    backgroundColor: Colors.card,
    borderWidth: 1,
    borderColor: Colors.cardBorder,
    borderRadius: Radius.lg,
    outlineWidth: 0,
    overflow: 'auto' as unknown as 'scroll',
    padding: Spacing.lg,
    gap: Spacing.sm,
  },
  message: {
    marginTop: Spacing.xs,
  },
  actions: {
    marginTop: Spacing.md,
    flexDirection: 'row',
    flexWrap: 'wrap',
    justifyContent: 'flex-end',
    gap: Spacing.sm,
  },
  button: {
    minHeight: 44,
    alignItems: 'center',
    justifyContent: 'center',
    paddingVertical: 10,
    paddingHorizontal: Spacing.md,
    borderRadius: Radius.md,
    borderWidth: 1,
    borderColor: Colors.accent,
  },
  destructiveButton: {
    borderColor: Colors.danger,
  },
  cancelButton: {
    borderColor: Colors.cardBorder,
  },
});
