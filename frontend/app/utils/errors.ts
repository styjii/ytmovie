/** Readable message of a caught value (`catch` does not guarantee an `Error`). */
export const errorMessage = (error: unknown) => (error instanceof Error ? error.message : String(error));
