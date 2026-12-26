/** Message lisible d'une valeur interceptée (`catch` ne garantit pas une `Error`). */
export const errorMessage = (error: unknown) => (error instanceof Error ? error.message : String(error));
