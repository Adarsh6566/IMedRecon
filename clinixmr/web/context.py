def shell(request):
    """Navigation for the application shell: only links the user's role may use."""
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        return {"nav": []}
    nav = [("Dashboard", "web:dashboard"), ("Cases", "cases:list")]
    if user.role == "admin":
        nav += [("Users", "accounts:users"), ("Case access", "cases:access")]
    return {"nav": nav, "current_path": request.path}
