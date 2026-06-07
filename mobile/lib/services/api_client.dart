import 'dart:convert';

import 'package:http/http.dart' as http;

import '../config.dart';

class ApiClient {
  ApiClient({
    required this.getAccessToken,
    required this.getRefreshToken,
    required this.storeTokens,
    required this.clearTokens,
    required this.onAuthFailure,
    http.Client? httpClient,
  }) : _http = httpClient ?? http.Client();

  final Future<String?> Function() getAccessToken;
  final Future<String?> Function() getRefreshToken;
  final Future<void> Function({required String accessToken, String? refreshToken}) storeTokens;
  final Future<void> Function() clearTokens;
  final Future<void> Function() onAuthFailure;
  final http.Client _http;

  Future<http.Response>? _refreshFuture;

  Future<http.Response> post(
    String path, {
    Map<String, dynamic>? body,
    bool auth = false,
  }) async {
    return _send('POST', path, body: body, auth: auth);
  }

  Future<http.Response> get(String path, {bool auth = false}) async {
    return _send('GET', path, auth: auth);
  }

  Future<http.Response> _send(
    String method,
    String path, {
    Map<String, dynamic>? body,
    bool auth = false,
  }) async {
    final headers = <String, String>{
      'Content-Type': 'application/json',
      'X-Client-Platform': 'mobile',
    };
    if (auth) {
      final token = await getAccessToken();
      if (token != null) headers['Authorization'] = 'Bearer $token';
    }
    final uri = Uri.parse('$apiBaseUrl$path');
    late http.Response response;
    if (method == 'POST') {
      response = await _http.post(uri, headers: headers, body: jsonEncode(body ?? {}));
    } else {
      response = await _http.get(uri, headers: headers);
    }
    if (auth && response.statusCode == 401) {
      final refreshed = await _refreshSingleFlight();
      if (!refreshed) {
        await clearTokens();
        await onAuthFailure();
        return response;
      }
      headers['Authorization'] = 'Bearer ${await getAccessToken()}';
      if (method == 'POST') {
        response = await _http.post(uri, headers: headers, body: jsonEncode(body ?? {}));
      } else {
        response = await _http.get(uri, headers: headers);
      }
    }
    return response;
  }

  Future<bool> _refreshSingleFlight() async {
    if (_refreshFuture != null) {
      final response = await _refreshFuture!;
      return response.statusCode == 200;
    }
    _refreshFuture = _doRefresh();
    try {
      final response = await _refreshFuture!;
      return response.statusCode == 200;
    } finally {
      _refreshFuture = null;
    }
  }

  Future<http.Response> _doRefresh() async {
    final refreshToken = await getRefreshToken();
    if (refreshToken == null) {
      return http.Response('{"error":"no refresh"}', 401);
    }
    final first = await _http.post(
      Uri.parse('$apiBaseUrl/api/v1/auth/refresh'),
      headers: {
        'Content-Type': 'application/json',
        'X-Client-Platform': 'mobile',
      },
      body: jsonEncode({'refresh_token': refreshToken}),
    );
    if (first.statusCode == 409) {
      await Future<void>.delayed(const Duration(milliseconds: 500));
      final retry = await _http.post(
        Uri.parse('$apiBaseUrl/api/v1/auth/refresh'),
        headers: {
          'Content-Type': 'application/json',
          'X-Client-Platform': 'mobile',
        },
        body: jsonEncode({'refresh_token': refreshToken}),
      );
      if (retry.statusCode != 200) {
        await clearTokens();
        await onAuthFailure();
        return retry;
      }
      final data = jsonDecode(retry.body) as Map<String, dynamic>;
      await storeTokens(
        accessToken: data['access_token'] as String,
        refreshToken: data['refresh_token'] as String?,
      );
      return retry;
    }
    if (first.statusCode != 200) {
      await clearTokens();
      await onAuthFailure();
      return first;
    }
    final data = jsonDecode(first.body) as Map<String, dynamic>;
    await storeTokens(
      accessToken: data['access_token'] as String,
      refreshToken: data['refresh_token'] as String?,
    );
    return first;
  }
}
