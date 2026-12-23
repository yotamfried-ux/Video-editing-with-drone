import React, { useEffect, useState, useCallback } from 'react';
import { View, StyleSheet, ScrollView, TextInput } from 'react-native';
import { showAlert } from '@/shared/lib/alert';
import { SafeArea } from '@/shared/components/SafeArea';
import { Text } from '@/shared/components/Text';
import { Card } from '@/shared/components/Card';
import { Button } from '@/shared/components/Button';
import { Spacer } from '@/shared/components/Spacer';
import { OperatorNav } from '@/features/operator/components/OperatorNav';
import { OperatorHeader } from '@/features/operator/components/OperatorHeader';
import { LoadErrorCard } from '@/features/operator/components/LoadErrorCard';
import { operatorFetch } from '@/features/operator/lib/operatorApi';
import type { OperatorSuggestion, OperatorSupportResponse, OperatorSupportTicket, SupportReplyResponse } from '@/features/operator/types/contracts';
import { Colors, Spacing } from '@/shared/constants/theme';

function TicketCard({ ticket, onReplied }: { ticket: OperatorSupportTicket; onReplied: () => void }) {
  const [reply, setReply] = useState(ticket.operator_reply ?? '');
  const [sending, setSending] = useState(false);

  const send = async () => {
    if (!reply.trim()) return;
    setSending(true);
    try {
      await operatorFetch<SupportReplyResponse>(`/api/support/${ticket.id}`, {
        method: 'PATCH',
        body: JSON.stringify({ reply: reply.trim() }),
      });
      onReplied();
    } catch (e: any) {
      showAlert('Failed to send reply', e.message);
    } finally {
      setSending(false);
    }
  };

  return (
    <Card bordered style={{ gap: Spacing.sm }}>
      <View style={styles.cardHead}>
        <Text variant="caption" color={Colors.textSecondary}>
          {new Date(ticket.created_at).toLocaleString()}
        </Text>
        <Text variant="caption" color={ticket.status === 'open' ? Colors.accent : Colors.success}>
          {ticket.status.toUpperCase()}
        </Text>
      </View>
      <Text variant="body">{ticket.message}</Text>
      <Spacer size={Spacing.xs} />
      <TextInput
        value={reply}
        onChangeText={setReply}
        placeholder="Write a reply…"
        accessibilityLabel="Reply"
        placeholderTextColor={Colors.textSecondary}
        multiline
        style={styles.input}
      />
      <Button
        label={ticket.status === 'replied' ? 'Update Reply' : 'Send Reply'}
        onPress={send}
        loading={sending}
        disabled={!reply.trim() || reply.trim() === (ticket.operator_reply ?? '')}
        variant="secondary"
        style={styles.send}
      />
    </Card>
  );
}

export default function OperatorSupportScreen() {
  const [tickets, setTickets] = useState<OperatorSupportTicket[]>([]);
  const [suggestions, setSuggestions] = useState<OperatorSuggestion[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const data = await operatorFetch<OperatorSupportResponse>('/api/operator/support');
      setTickets(data.tickets ?? []);
      setSuggestions(data.suggestions ?? []);
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not load support messages');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { load(); }, [load]);

  return (
    <SafeArea width="operator">
      <View style={styles.container}>
        <OperatorNav />
        <ScrollView contentContainerStyle={{ gap: Spacing.md, paddingBottom: Spacing.xl }}>
          <OperatorHeader title="Support" subtitle="Messages from users" onRefresh={load} refreshing={loading} />
          {error ? <LoadErrorCard title="Could not load support" message={error} onRetry={load} /> : null}

          <Text variant="title">Tickets ({tickets.length})</Text>
          {!loading && !error && tickets.length === 0 && (
            <Text variant="body" color={Colors.textSecondary}>No tickets.</Text>
          )}
          {tickets.map((t) => (
            <TicketCard key={t.id} ticket={t} onReplied={load} />
          ))}

          <Spacer size={Spacing.md} />
          <Text variant="title">Suggestions ({suggestions.length})</Text>
          {!loading && !error && suggestions.length === 0 && (
            <Text variant="body" color={Colors.textSecondary}>No suggestions.</Text>
          )}
          {suggestions.map((s) => (
            <Card key={s.id} bordered style={{ gap: 4 }}>
              <Text variant="caption" color={Colors.textSecondary}>
                {new Date(s.created_at).toLocaleString()}
              </Text>
              <Text variant="body">{s.message}</Text>
            </Card>
          ))}
        </ScrollView>
      </View>
    </SafeArea>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1, padding: Spacing.lg },
  send: { alignSelf: 'flex-end', minHeight: 44 },
  cardHead: { flexDirection: 'row', justifyContent: 'space-between' },
  input: {
    backgroundColor: Colors.background,
    color: Colors.textPrimary,
    borderRadius: 12,
    padding: Spacing.md,
    borderWidth: 1,
    borderColor: Colors.cardBorder,
    fontSize: 15,
    minHeight: 60,
    textAlignVertical: 'top',
  },
});
