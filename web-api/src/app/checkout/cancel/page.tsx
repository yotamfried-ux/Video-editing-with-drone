import { CheckoutShell } from '../CheckoutShell';

export default function CheckoutCancelPage() {
  return (
    <CheckoutShell
      icon="info"
      title="Payment cancelled"
      actions={<a className="primary" href="/discover">Back to the clips</a>}
    >
      No charge was made. The clip is still on sale until its time runs out.
    </CheckoutShell>
  );
}
