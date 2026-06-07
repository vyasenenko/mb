import 'package:flutter_secure_storage/flutter_secure_storage.dart';

abstract class TokenStorage {
  Future<void> write({required String key, required String? value});
  Future<String?> read({required String key});
  Future<void> delete({required String key});
}

class FlutterSecureTokenStorage implements TokenStorage {
  FlutterSecureTokenStorage([FlutterSecureStorage? storage])
      : _storage = storage ?? const FlutterSecureStorage();

  final FlutterSecureStorage _storage;

  @override
  Future<void> write({required String key, required String? value}) =>
      _storage.write(key: key, value: value);

  @override
  Future<String?> read({required String key}) => _storage.read(key: key);

  @override
  Future<void> delete({required String key}) => _storage.delete(key: key);
}

class SecureSessionStore {
  SecureSessionStore({TokenStorage? storage})
      : _storage = storage ?? FlutterSecureTokenStorage();

  final TokenStorage _storage;
  static const _refreshKey = 'refresh_token';

  Future<String?> readRefreshToken() => _storage.read(key: _refreshKey);

  Future<void> writeRefreshToken(String refreshToken) =>
      _storage.write(key: _refreshKey, value: refreshToken);

  Future<void> clear() => _storage.delete(key: _refreshKey);
}
