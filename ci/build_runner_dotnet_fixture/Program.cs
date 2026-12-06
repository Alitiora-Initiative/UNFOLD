Console.WriteLine("C# fixture: PASS");
if (6 * 7 != 42)
{
    Environment.ExitCode = 1;
}
