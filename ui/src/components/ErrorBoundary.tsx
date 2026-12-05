import { Component, type ReactNode } from 'react';
import { MessageBar, MessageBarBody, MessageBarTitle } from '@fluentui/react-components';

export class ErrorBoundary extends Component<{ children: ReactNode }, { err?: Error }> {
  state: { err?: Error } = {};
  static getDerivedStateFromError(err: Error) { return { err }; }
  render() {
    if (this.state.err) return <div style={{ padding: 24 }}><MessageBar intent="error" role="alert"><MessageBarBody><MessageBarTitle>This view crashed</MessageBarTitle>{this.state.err.message}. Switch views or reload to recover.</MessageBarBody></MessageBar></div>;
    return this.props.children;
  }
}
