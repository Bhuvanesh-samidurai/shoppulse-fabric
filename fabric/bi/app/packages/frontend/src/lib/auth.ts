/** Entra sign-in for write-back. Configured by packages/frontend/.env.*.local (see .env.example); without it the app is demo only. */
import { PublicClientApplication } from '@azure/msal-browser';
import type { UdfTarget } from '../data/udf';

export interface WriteBackSession {
  target: UdfTarget;
  /** Opens the Microsoft sign-in popup; call from a click. Returns the account name. */
  signIn(): Promise<string>;
  getToken(): Promise<string>;
}

export async function writeBackSession(): Promise<WriteBackSession | null> {
  const env = import.meta.env;
  const { VITE_ENTRA_TENANT_ID: tenant, VITE_ENTRA_CLIENT_ID: clientId, VITE_UDF_WORKSPACE_ID: workspaceId, VITE_UDF_ITEM_ID: itemId } = env;
  if (!tenant || !clientId || !workspaceId || !itemId) return null;
  const scopes = [env.VITE_UDF_SCOPE || 'https://analysis.windows.net/powerbi/api/UserDataFunction.Execute.All'];
  const msal = new PublicClientApplication({
    auth: { clientId, authority: `https://login.microsoftonline.com/${tenant}`, redirectUri: window.location.origin },
    cache: { cacheLocation: 'sessionStorage' },
  });
  await msal.initialize();
  return {
    target: { workspaceId, itemId },
    async signIn() {
      const result = await msal.loginPopup({ scopes, prompt: 'select_account' });
      msal.setActiveAccount(result.account);
      return result.account.username;
    },
    async getToken() {
      const account = msal.getActiveAccount();
      if (!account) throw new Error('Sign in first.');
      return (await msal.acquireTokenSilent({ scopes, account })).accessToken;
    },
  };
}
