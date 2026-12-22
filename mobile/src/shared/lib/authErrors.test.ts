import { authErrorMessage } from './authErrors';

describe('authErrorMessage', () => {
  it('does not reveal whether an email has an account', () => {
    const wrongPassword = authErrorMessage({ code: 'auth/wrong-password' });
    expect(authErrorMessage({ code: 'auth/user-not-found' })).toBe(wrongPassword);
    expect(authErrorMessage({ code: 'auth/invalid-credential' })).toBe(wrongPassword);
  });

  it('never shows SDK internals', () => {
    for (const err of [new Error('Firebase: Error (auth/internal-error).'), { code: 'auth/new-code' }, null, 'x']) {
      expect(authErrorMessage(err)).toBe('Something went wrong. Please try again.');
    }
  });
});
