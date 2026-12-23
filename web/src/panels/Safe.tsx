import { Component, type ReactNode } from 'react';

/** When a view breaks, this says so and leads back to the whole platform, instead of an empty page. */
export class Safe extends Component<{ children: ReactNode }, { broken: boolean }> {
  state = { broken: false };
  static getDerivedStateFromError = () => ({ broken: true });
  back = () => {
    const graph = new URLSearchParams(location.hash.slice(1)).get('graph');
    history.replaceState(null, '', graph ? `#graph=${encodeURIComponent(graph)}` : location.pathname);
    this.setState({ broken: false });
  };
  render() {
    if (!this.state.broken) return this.props.children;
    return (
      <div className="notice" role="alert">
        <p>This view broke</p>
        <button className="pill" onClick={this.back}>
          Show the whole platform
        </button>
      </div>
    );
  }
}
