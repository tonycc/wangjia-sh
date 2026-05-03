export type HttpMethod = "GET" | "POST" | "PATCH" | "PUT" | "DELETE";

export interface ApiRequestOptions {
  method: HttpMethod;
  path: string;
  body?: unknown;
  headers?: Record<string, string>;
}

export type RequestTransport = <TResponse>(options: ApiRequestOptions) => Promise<TResponse>;

let activeTransport: RequestTransport = async <TResponse>({
  method,
  path,
  body,
  headers,
}: ApiRequestOptions): Promise<TResponse> => {
  if (typeof fetch === "undefined") {
    throw new Error("No request transport configured.");
  }

  const response = await fetch(path, {
    method,
    headers: {
      "content-type": "application/json",
      ...headers,
    },
    body: body === undefined ? undefined : JSON.stringify(body),
  });

  if (!response.ok) {
    throw new Error(`API request failed: ${response.status}`);
  }

  if (response.status === 204) {
    return undefined as TResponse;
  }

  return (await response.json()) as TResponse;
};

export function setRequestTransport(transport: RequestTransport): void {
  activeTransport = transport;
}

export function apiRequest<TResponse>(options: ApiRequestOptions): Promise<TResponse> {
  return activeTransport<TResponse>(options);
}
