import 'dart:convert';

import 'package:flutter/foundation.dart';
import 'package:http/http.dart' as http;

import '../config.dart';
import '../models/auth_login_result.dart';
import '../services/api_client.dart';
import '../services/secure_session_store.dart';

class AuthProvider extends ChangeNotifier {
  AuthProvider({SecureSessionStore? store, http.Client? httpClient})
      : _store = store ?? SecureSessionStore(),
        _http = httpClient ?? http.Client();

  final SecureSessionStore _store;
  final http.Client _http;
  String? _accessToken;
  bool _authenticated = false;
  bool _loginRequired = false;

  bool get isAuthenticated => _authenticated;
  bool get loginRequired => _loginRequired;
  String? get accessToken => _accessToken;

  late final ApiClient api = ApiClient(
    httpClient: _http,
    getAccessToken: () async => _accessToken,
    getRefreshToken: _store.readRefreshToken,
    storeTokens: ({required String accessToken, String? refreshToken}) async {
      _accessToken = accessToken;
      if (refreshToken != null) {
        await _store.writeRefreshToken(refreshToken);
      }
      _authenticated = true;
      _loginRequired = false;
      notifyListeners();
    },
    clearTokens: () async {
      _accessToken = null;
      _authenticated = false;
      await _store.clear();
      notifyListeners();
    },
    onAuthFailure: () async {
      _loginRequired = true;
      _authenticated = false;
      notifyListeners();
    },
  );

  Future<AuthLoginResult> login(String email, String password) async {
    try {
      final response = await _http.post(
        Uri.parse('$apiBaseUrl/api/v1/auth/login'),
        headers: {
          'Content-Type': 'application/json',
          'X-Client-Platform': 'mobile',
        },
        body: jsonEncode({'email': email, 'password': password}),
      );
      if (response.statusCode == 200) {
        final data = jsonDecode(response.body) as Map<String, dynamic>;
        _accessToken = data['access_token'] as String;
        final refresh = data['refresh_token'] as String?;
        if (refresh != null) {
          await _store.writeRefreshToken(refresh);
        }
        _authenticated = true;
        _loginRequired = false;
        notifyListeners();
        return const AuthLoginResult.success();
      }
      if (response.statusCode == 401) {
        return const AuthLoginResult.invalidCredentials();
      }
      if (response.statusCode >= 500) {
        return AuthLoginResult.serverError(response.statusCode);
      }
      return AuthLoginResult.serverError(response.statusCode);
    } on http.ClientException {
      return const AuthLoginResult.networkError();
    } catch (_) {
      return const AuthLoginResult.networkError();
    }
  }

  Future<void> logout() async {
    final refresh = await _store.readRefreshToken();
    if (refresh != null) {
      await _http.post(
        Uri.parse('$apiBaseUrl/api/v1/auth/logout'),
        headers: {
          'Content-Type': 'application/json',
          'X-Client-Platform': 'mobile',
        },
        body: jsonEncode({'refresh_token': refresh}),
      );
    }
    _accessToken = null;
    await _store.clear();
    _loginRequired = true;
    _authenticated = false;
    notifyListeners();
  }

  Future<void> bootstrap() async {
    final refresh = await _store.readRefreshToken();
    if (refresh == null) {
      _authenticated = false;
      _loginRequired = true;
      notifyListeners();
      return;
    }
    final response = await _http.post(
      Uri.parse('$apiBaseUrl/api/v1/auth/refresh'),
      headers: {
        'Content-Type': 'application/json',
        'X-Client-Platform': 'mobile',
      },
      body: jsonEncode({'refresh_token': refresh}),
    );
    if (response.statusCode != 200) {
      await _store.clear();
      _accessToken = null;
      _authenticated = false;
      _loginRequired = true;
      notifyListeners();
      return;
    }
    final data = jsonDecode(response.body) as Map<String, dynamic>;
    _accessToken = data['access_token'] as String;
    if (data['refresh_token'] != null) {
      await _store.writeRefreshToken(data['refresh_token'] as String);
    }
    _authenticated = true;
    _loginRequired = false;
    notifyListeners();
  }
}
