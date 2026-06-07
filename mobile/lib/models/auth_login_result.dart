enum AuthLoginFailureKind {
  invalidCredentials,
  serverError,
  networkError,
}

class AuthLoginResult {
  const AuthLoginResult.success()
      : success = true,
        failureKind = null,
        statusCode = null;

  const AuthLoginResult.invalidCredentials()
      : success = false,
        failureKind = AuthLoginFailureKind.invalidCredentials,
        statusCode = 401;

  const AuthLoginResult.serverError(this.statusCode)
      : success = false,
        failureKind = AuthLoginFailureKind.serverError;

  const AuthLoginResult.networkError()
      : success = false,
        failureKind = AuthLoginFailureKind.networkError,
        statusCode = null;

  final bool success;
  final AuthLoginFailureKind? failureKind;
  final int? statusCode;

  String get message {
    switch (failureKind) {
      case AuthLoginFailureKind.invalidCredentials:
        return 'Invalid credentials';
      case AuthLoginFailureKind.serverError:
        final code = statusCode;
        if (code == null) {
          return 'Server error. Check that the API is running.';
        }
        return 'Server error ($code). Check that the API is running.';
      case AuthLoginFailureKind.networkError:
        return 'Cannot reach server. Check network and API_BASE_URL.';
      case null:
        return '';
    }
  }
}
