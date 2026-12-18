'use client';

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { apiRequest } from '@/lib/api';
import { useAuth } from '@/lib/auth';

export function useApiQuery<T>(path: string, key: unknown[] = []) {
  const { token } = useAuth();
  return useQuery({
    queryKey: ['api', path, ...key],
    queryFn: () => apiRequest<T>(path, { token }),
    enabled: Boolean(token),
    retry: (count, error) => count < 1 && !(error instanceof Error && 'status' in error && (error as {status?: number}).status === 404)
  });
}

export function useApiMutation<TData = unknown, TVariables = unknown>(path: string, method = 'POST') {
  const { token } = useAuth();
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: TVariables) => apiRequest<TData>(path, {
      method, token,
      body: body instanceof FormData ? body : JSON.stringify(body)
    }),
    onSuccess: () => client.invalidateQueries({ queryKey: ['api'] })
  });
}
