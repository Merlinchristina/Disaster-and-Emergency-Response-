/**
 * Safe error message extraction helper and email format validation.
 * Extracts clean, human-readable strings from various error shapes:
 * - Plain strings
 * - FastAPI validation errors (detail: [{ loc, msg, type }])
 * - Axios/Fetch error objects ({ detail: "...", message: "..." })
 * - Nested objects, without ever displaying "[object Object]"
 * - Strips sensitive internal technical tokens/stack traces
 */

export const EMAIL_FORMAT_REGEX =
  /^(?!\.)(?!.*\.\.)[a-zA-Z0-9_.+-]+@(?!\.)(?!.*\.\.)[a-zA-Z0-9-]+(?:\.[a-zA-Z0-9-]+)+$/;

export function isValidEmailFormat(email: string): boolean {
  const trimmed = email.trim();
  if (!trimmed) return false;
  return EMAIL_FORMAT_REGEX.test(trimmed);
}

interface FastApiDetailItem {
  loc?: (string | number)[];
  msg?: string;
  type?: string;
}

/**
 * Extracts a concise, human-readable error message from an unknown API response or caught exception.
 */
export function extractErrorMessage(
  error: unknown,
  fallback: string = "An unexpected error occurred. Please try again."
): string {
  if (!error) {
    return fallback;
  }

  // Plain string
  if (typeof error === "string") {
    const trimmed = error.trim();
    return sanitizeErrorMessage(trimmed || fallback);
  }

  // Standard JS Error
  if (error instanceof Error) {
    return sanitizeErrorMessage(error.message || fallback);
  }

  // Objects (API response body, Axios error, Fetch error)
  if (typeof error === "object" && error !== null) {
    const obj = error as Record<string, unknown>;

    // Handle Axios error structure (e.g. error.response.data)
    if (obj.response && typeof obj.response === "object" && obj.response !== null) {
      const respData = (obj.response as Record<string, unknown>).data;
      if (respData !== undefined) {
        return extractErrorMessage(respData, fallback);
      }
    }

    // Handle FastAPI detail
    if ("detail" in obj && obj.detail !== undefined && obj.detail !== null) {
      const detail = obj.detail;

      // detail is string
      if (typeof detail === "string") {
        return sanitizeErrorMessage(detail.trim() || fallback);
      }

      // detail is array of FastAPI validation error items
      if (Array.isArray(detail)) {
        const messages: string[] = [];
        for (const item of detail) {
          if (typeof item === "string") {
            messages.push(item);
          } else if (typeof item === "object" && item !== null) {
            const itemObj = item as FastApiDetailItem;
            if (itemObj.msg) {
              // Clean common FastAPI prefixes like "Value error, "
              let cleanMsg = itemObj.msg.replace(/^value error,\s*/i, "");
              // Capitalize first letter
              cleanMsg = cleanMsg.charAt(0).toUpperCase() + cleanMsg.slice(1);

              // If loc is present (e.g. ['body', 'password']), include the field name for clear context
              if (itemObj.loc && Array.isArray(itemObj.loc) && itemObj.loc.length > 0) {
                const fieldName = itemObj.loc[itemObj.loc.length - 1];
                if (typeof fieldName === "string" && fieldName !== "body") {
                  const humanField = fieldName
                    .replace(/_/g, " ")
                    .replace(/\b\w/g, (c) => c.toUpperCase());
                  // Avoid redundant "Password: Password must..."
                  if (!cleanMsg.toLowerCase().startsWith(humanField.toLowerCase())) {
                    cleanMsg = `${humanField}: ${cleanMsg}`;
                  }
                }
              }

              messages.push(cleanMsg);
            }
          }
        }
        if (messages.length > 0) {
          return sanitizeErrorMessage(messages.join(". "));
        }
      }

      // detail is an object
      if (typeof detail === "object") {
        return extractErrorMessage(detail, fallback);
      }
    }

    // Handle { message: "..." }
    if ("message" in obj && typeof obj.message === "string" && obj.message.trim()) {
      return sanitizeErrorMessage(obj.message.trim());
    }

    // Handle { error: "..." }
    if ("error" in obj && typeof obj.error === "string" && obj.error.trim()) {
      return sanitizeErrorMessage(obj.error.trim());
    }

    // Handle { title: "..." }
    if ("title" in obj && typeof obj.title === "string" && obj.title.trim()) {
      return sanitizeErrorMessage(obj.title.trim());
    }
  }

  return fallback;
}

/**
 * Strips technical stack traces, SQL errors, internal tokens, or raw JSON
 */
function sanitizeErrorMessage(msg: string): string {
  if (!msg) return "An error occurred.";

  // If somehow "[object Object]" is encountered
  if (msg.includes("[object Object]")) {
    return "Invalid request or validation failed. Please check your inputs.";
  }

  // Prevent internal SQL or stacktrace leaks
  if (/sqlite|syntaxerror|traceback|line \d+|pydantic_core/i.test(msg)) {
    return "The request could not be processed due to a validation error. Please verify your details.";
  }

  return msg;
}

/**
 * Checks if an error is a browser network connection failure (e.g. Failed to fetch, NetworkError, ECONNREFUSED).
 */
export function isNetworkConnectionError(error: unknown): boolean {
  if (!error) return false;
  if (error instanceof TypeError && /failed to fetch|networkerror|load failed/i.test(error.message)) {
    return true;
  }
  if (error instanceof Error && /failed to fetch|networkerror|load failed|econnrefused|connection refused|network request failed/i.test(error.message)) {
    return true;
  }
  if (typeof error === "string" && /failed to fetch|networkerror|load failed|econnrefused/i.test(error)) {
    return true;
  }
  return false;
}

/**
 * Returns a clear, actionable diagnostic message when the backend server is unreachable.
 */
export function getNetworkErrorMessage(targetUrl?: string): string {
  const destination = targetUrl ? ` at ${targetUrl}` : "";
  return `Unable to connect to the backend server${destination}. Please verify that the ResQCommand FastAPI backend is running on port 8000.`;
}
