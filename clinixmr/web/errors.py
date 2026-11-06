"""Generic error pages: no detail, no echo of the request path or of any identifier."""
from django.shortcuts import render


def forbidden(request, exception=None):
    return render(request, "web/errors/403.html", status=403)


def not_found(request, exception=None):
    return render(request, "web/errors/404.html", status=404)


def server_error(request):
    from django.http import HttpResponseServerError
    return HttpResponseServerError("<!doctype html><title>Server error</title><h1>Something went wrong</h1><p>The error was recorded. Return to the <a href='/'>dashboard</a>.</p>")
