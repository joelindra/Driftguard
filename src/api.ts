export function getToken() {
  return sessionStorage.getItem('driftguard-token') || '';
}
export async function request<T>(path: string, options?: RequestInit): Promise<T> {
  const token = getToken();
  const response = await fetch('/api' + path, {
    ...options,
    headers: {
      'Content-Type': 'application/json',
      ...(token ? { Authorization: 'Bearer ' + token } : {}),
      ...options?.headers,
    },
  });
  if (!response.ok) {
    const data = await response.json().catch(() => ({}));
    if (Array.isArray(data.detail)) {
      throw new Error(
        data.detail
          .slice(0, 3)
          .map((v: { loc: string[]; msg: string }) => v.loc.slice(1).join(' › ') + ' — ' + v.msg)
          .join(' · '),
      );
    }
    throw new Error(
      response.status === 401
        ? 'AUTH_REQUIRED'
        : typeof data.detail === 'string'
          ? data.detail
          : 'Request failed. Please check the server and try again.',
    );
  }
  return response.json();
}
export async function downloadEvidence(id: string, area = 'incidents') {
  const token = getToken();
  const response = await fetch(`/api/${area}/${id}/evidence`, {
    headers: token ? { Authorization: 'Bearer ' + token } : {},
  });
  if (!response.ok) throw new Error('Evidence download failed. Please try again.');
  const url = URL.createObjectURL(await response.blob());
  const link = document.createElement('a');
  link.href = url;
  link.download = `driftguard-${id}-evidence.zip`;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
